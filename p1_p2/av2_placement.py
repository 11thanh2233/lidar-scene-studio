"""Native AV2 map evidence feeding the shared mesh placement and rasterizer."""
from collections import Counter
from functools import partial
import json

import numpy as np
from matplotlib.path import Path as Polygon
from scipy.spatial import cKDTree

from av2_adapter import transform
from av2_rays import raycast
from animal_donors import SOURCES
from p2_classes import EXTRA_ANIMALS, EXTRA_MESH_CLASSES, EXTRA_ROADSIDE, MESH_LANE_VEHICLES, MESH_PEDESTRIANS, STATIC
from p2_ground import GroundContact, LaneHeadings
from phase2a_diagnostic import Scene
from phase2b_validate import render_camera
from phase2c_benchmark import revalidate
from phase2c_foreground_depth import clip_with_depth
from phase2c_material import camera_appearance


def interpolate(points, values):
    distance = np.r_[0., np.cumsum(np.linalg.norm(np.diff(points,axis=0),axis=1))]
    return np.column_stack([np.interp(values*distance[-1],distance,axis) for axis in points.T])


class NativeScene(Scene):
    def __init__(self, service, log, frame, points, g):
        app = service.app
        self.core, self.insert, self.frame, self.points, self.g = app.core, app.insert, frame, points, g
        self.model = GroundContact(self.core, service.index, frame, points, g)
        self.model.map_basis = "AV2_VECTOR_MAP"
        self.model.exact_road = self.exact_footprint
        self.obstacles = app.insert.obstacles(points,g)
        self.obstacle_tree = cKDTree(self.obstacles[:,:2])
        self.boxes = frame["boxes"]+[dict(app.core.EGO,yaw=0.)]
        self.centers = np.array([[b["x"],b["y"]] for b in self.boxes])
        self.radii = np.array([np.hypot(b["length"],b["width"])/2 for b in self.boxes])
        sweep = frame["native_ns"]
        self.ego = log.pose(sweep)
        self.lanes = []
        layers = json.loads(log.map_path.read_text(encoding="utf-8")) if log.map_path else {}
        for lane in layers.get("lane_segments",{}).values():
            boundaries = [np.array([[p[k] for k in ("x","y","z")] for p in lane[edge]])
                          for edge in ("left_lane_boundary","right_lane_boundary")]
            if any(len(points)<2 for points in boundaries):
                continue
            left,right = [transform(points,np.linalg.inv(self.ego)) for points in boundaries]
            length = max(np.linalg.norm(np.diff(p,axis=0),axis=1).sum() for p in (left,right))
            distance = np.linspace(0,1,max(3,int(length)+1))
            center = (interpolate(left,distance)+interpolate(right,distance))*.5
            if not (np.linalg.norm(center[:,:2],axis=1)<60).any():
                continue
            direction = np.gradient(center[:,:2],axis=0)
            yaw = np.arctan2(direction[:,1],direction[:,0])
            self.lanes.append((Polygon(np.r_[left[:,:2],right[::-1,:2]]),center,yaw))
        self.raster = None
        raster = next((log.path/"map").glob("*ground_height_surface*.npy"),None)
        calibration = next((log.path/"map").glob("*img_Sim2_city.json"),None)
        if raster and calibration:
            self.raster = np.load(raster,mmap_mode="r",allow_pickle=False)
            self.raster_pose = json.loads(calibration.read_text(encoding="utf-8"))

    def raster_height(self, box):
        if self.raster is None:
            return None
        xyz = transform(np.array([[box["x"],box["y"],box["z"]-box["height"]/2]]),self.ego)[0]
        r = np.array(self.raster_pose["R"]).reshape(2,2)
        x,y = np.rint((r@xyz[:2]+self.raster_pose["t"])*self.raster_pose["s"]).astype(int)
        if 0<=y<self.raster.shape[0] and 0<=x<self.raster.shape[1] and np.isfinite(self.raster[y,x]):
            return float(self.raster[y,x]), float(xyz[2])
        return None

    def footprint_points(self, box):
        x,y = np.meshgrid(np.linspace(-.5,.5,5),np.linspace(-.5,.5,5))
        uv = np.column_stack((x.ravel()*box["length"],y.ravel()*box["width"]))
        c,s = np.cos(box["yaw"]),np.sin(box["yaw"])
        points = uv@[[c,s],[-s,c]]+[box["x"],box["y"]]
        return points

    def exact_footprint(self, box):
        return self.g.exact(self.footprint_points(box),box["label"] in MESH_PEDESTRIANS).all()

    def supports_class(self, box, label):
        xy = self.footprint_points(self.core.footprint_box(box))
        on_road = self.g.on_native_road
        crossing = self.g.on_crossing
        edge = self.g.near_native_road_edge
        if label in MESH_LANE_VEHICLES:
            return on_road(xy).all()
        if label in MESH_PEDESTRIANS:
            return crossing(xy).all()
        if label in SOURCES or label in EXTRA_ANIMALS:
            return (crossing(xy) | (~on_road(xy) & edge(xy))).all()
        if label in STATIC or label in EXTRA_ROADSIDE:
            return edge(xy).all() and not crossing(xy).any()
        return False

    def headings(self, x, y):
        return [yaw[np.square(points[:,:2]-[x,y]).sum(axis=1).argmin()]
                for polygon,points,yaw in self.lanes if polygon.contains_point([x,y])]

    def hypotheses(self, label):
        if label not in MESH_LANE_VEHICLES:
            if label not in {"pedestrian",*SOURCES,*STATIC,*EXTRA_MESH_CLASSES}:
                return
            axis = np.arange(-42.5,43,1)
            x,y = np.meshgrid(axis,axis)
            xy = np.column_stack([x.ravel(),y.ravel()])
            r = np.linalg.norm(xy,axis=1)
            xy = xy[(r>=5)&(r<=42)&~self.g._lookup(self.g.obst,xy)]
            crossing = self.g.on_crossing(xy)
            if label in MESH_PEDESTRIANS:
                mask = crossing
            elif label in SOURCES or label in EXTRA_ANIMALS:
                mask = crossing | (~self.g.on_native_road(xy) & self.g.near_native_road_edge(xy))
            else:
                mask = ~crossing & self.g.near_native_road_edge(xy)
            for x,y in xy[mask]:
                yield dict(x=float(x),y=float(y),yaw=None)
            return
        for _, center, angles in self.lanes:
            for (x,y,_),yaw in zip(center,angles):
                distance = np.hypot(x,y)
                if 5<=distance<=42:
                    yield dict(x=float(x),y=float(y),yaw=float(yaw))


def select_layout(scene, rays, bank, mode, picks, asset_name, count, seed):
    rejected = Counter()
    rng = np.random.default_rng(seed)
    owners = np.zeros(len(scene.points),np.uint8)
    assets = {}
    poses = []
    notes = []
    options = list(bank.items())
    if not options:
        return poses, assets, scene.points, owners, Counter({"NO_COMPATIBLE_AV2_ASSET":1}), notes
    if mode == "manual":
        requests = [(pick, [(name,value) for name,value in options if value[0]==pick.get("label")
                             and (not pick.get("asset") or name==pick["asset"])]) for pick in picks]
    else:
        groups = {}
        for name,value in options:
            if not asset_name or asset_name==name:
                groups.setdefault(value[0], []).append((name,value))
        if not groups:
            return poses,assets,scene.points,owners,Counter({"ASSET_NOT_REGISTERED_FOR_CLASS":1}),notes
        lanes = list(scene.hypotheses("car")) if any(label in MESH_LANE_VEHICLES for label in groups) else []
        proposals = {}
        for label, choices in groups.items():
            candidates = list(lanes) if label in MESH_LANE_VEHICLES else list(scene.hypotheses(label))
            if mode=="b0":
                candidates.sort(key=lambda p:np.hypot(p["x"],p["y"]))
            else:
                rng.shuffle(choices)
                rng.shuffle(candidates)
            proposals[label] = iter(candidates[:180])
        def interleave():
            order = list(groups)
            if mode!="b0":
                rng.shuffle(order)
            for _ in range(180):
                for label in order:
                    p = next(proposals[label],None)
                    if p is not None:
                        yield p,groups[label]
        requests = interleave()
    cloud = scene.points
    expensive = 0
    for index,(request, choices) in enumerate(requests):
        if len(poses) >= count or expensive>=18 or index>=360:
            break
        x,y = float(request["x"]),float(request["y"])
        yaw = request.get("yaw")
        if yaw is None and mode=="p1" and choices and choices[0][1][0] in EXTRA_MESH_CLASSES:
            yaw = float(rng.uniform(-np.pi,np.pi))
        local_rejects = Counter()
        if not choices:
            local_rejects["NO_COMPATIBLE_AV2_ASSET"] += 1
        else:
            used = {row["asset"] for row in poses}
            ordered = choices if mode=="b0" else sorted(choices,key=lambda entry:entry[0] in used)
            search = ordered if mode=="manual" else ordered[:3]
            for name,(semantic,mesh) in search:
                angle = yaw
                if semantic in MESH_LANE_VEHICLES:
                    heading = scene.headings(x,y)
                    if not heading or (angle is not None and all(abs(LaneHeadings.difference(angle,d))>LaneHeadings.MAX_DEVIATION for d in heading)):
                        local_rejects["LANE_HEADING_UNVERIFIED_OR_INCOMPATIBLE"] += 1
                        continue
                    angle = heading[0] if angle is None else angle
                elif angle is None:
                    angle = float(rng.uniform(-np.pi,np.pi)) if mode=="p1" else 0.
                support = semantic if semantic in MESH_LANE_VEHICLES else "pedestrian"
                dims = dict(zip(("length","width","height"),mesh.size))
                row = dict(x=x,y=y,yaw=angle,label=support)
                if not scene.supports_class(dict(row,**dims),semantic):
                    local_rejects["AV2_CLASS_SURFACE_UNSUPPORTED"] += 1
                    continue
                valid, reasons = revalidate(scene,{"physical_grid":{"valid_poses":[row]}},mesh)
                local_rejects.update(reasons)
                if not valid:
                    continue
                pose = valid[0]
                box = pose["box"]
                if not scene.supports_class(box,semantic):
                    local_rejects["AV2_CLASS_FOOTPRINT_AFTER_TILT"] += 1
                    continue
                if any(scene.core.bev_overlap(scene.core.footprint_box(box),scene.core.footprint_box(p["box"]),
                                              scene.insert.GAP) for p in poses):
                    local_rejects["SYNTHETIC_COLLISION"] += 1
                    continue
                raster = scene.raster_height(box)
                if raster is not None and abs(raster[0]-raster[1])>scene.insert.MAX_DZ:
                    local_rejects["NATIVE_RASTER_GROUND_DISAGREEMENT"] += 1
                    continue
                ident = request.get("id",len(poses)+1)
                box.update(synthetic=True, label=semantic, pick=index, mesh=True)
                pose.update(index=index,object_id=ident,asset=name,mesh_sha256=mesh.sha256,
                            world_transform=scene.ego@pose["transform"],raster_ground_m=raster)
                expensive += 1
                assets[name] = mesh
                candidate_cloud, candidate_ids = raycast(scene,rays,assets,[pose],initial=(cloud,owners) if poses else None)
                if not ({ident}|{p["object_id"] for p in poses}) <= set(np.unique(candidate_ids)):
                    local_rejects["NO_RECORDED_RAY_SURFACE_HITS"] += 1
                    continue
                poses.append(pose)
                cloud, owners = candidate_cloud, candidate_ids
                break
        rejected.update(local_rejects)
        if mode=="manual":
            notes.append(dict(id=request["id"],placed=bool(poses and poses[-1]["index"]==index), why=dict(local_rejects),
                              tried=len(choices), asset=poses[-1]["asset"] if poses and poses[-1]["index"]==index else ""))
    return poses, assets, cloud, owners, rejected, notes


def rgb_layout(scene, poses, assets, camera, original, cloud, owners):
    appearance = {name:camera_appearance(scene,assets[name],poses,camera,original) for name in {p["asset"] for p in poses}}
    for shader in appearance.values():
        shader.clip_foreground = partial(clip_with_depth,evidence=None)
    rgb, depth, instance, _, records = render_camera(scene,assets,poses,camera,original,cloud,owners,appearance)
    if not np.array_equal(np.isfinite(depth),instance>0):
        raise ValueError("AV2_INSTANCE_DEPTH_MISMATCH")
    return rgb,depth,instance,records
