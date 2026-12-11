"""Native AV2 implementation of Studio's shared dataset and preview interfaces."""
from collections import Counter, OrderedDict
from functools import cached_property, lru_cache
from copy import deepcopy
import hashlib
import io
import json
import secrets
import tempfile
from pathlib import Path
from threading import RLock
import time
import zipfile

import cv2
import numpy as np
from PIL import Image
from matplotlib.path import Path as Polygon
from scipy.spatial.transform import Rotation

from av2_adapter import LIDAR_MAPPING_SOURCE, transform
from av2_rain import encode, frame_state, jpeg, overlay
from av2_rays import apply_weather, rain_returns
from av2_placement import NativeScene, rgb_layout, select_layout
from synthetic_assets import SyntheticAssets, annotate_pose, mesh_sources
from p2_classes import SMALL_LAYOUT_FALLBACK_CLASSES, canonical_class
from mesh_weather import weather_rgb
from rain_audit import audit_camera
from p2_render import cuboid_overlay


NAME = "Argoverse 2 Sensor"
EXPORT_REASON = "TRAINING_EXPORT_LOCKED · Bản thử nghiệm AV2 chỉ dùng để kiểm duyệt"
CAMERA_DELTA_NS = 25_000_000
CAMERA_RESULTS = {
    "VISIBLE_RENDERED": ("visible", "NO_OCCLUSION_DETECTED"),
    "VISIBLE_WITH_UNCERTAIN_FOREGROUND": ("visible", "UNCERTAIN_FOREGROUND"),
    "PARTIALLY_OCCLUDED": ("partial", "PARTIALLY_OCCLUDED_ESTIMATED"),
    "FULLY_OCCLUDED": ("fully_occluded", "FULLY_OCCLUDED_ESTIMATED"),
    "OUT_OF_VIEW": ("out_of_view", "OUT_OF_VIEW"),
    "RENDER_FAILED": ("failed", "NOT_RENDERED"),
    "CAMERA_UNAVAILABLE": ("failed", "CAMERA_UNAVAILABLE"),
}
MOVING_VEHICLE_CATEGORIES = {
    "REGULAR_VEHICLE": "car", "TRUCK": "truck", "BUS": "bus",
    "VEHICULAR_TRAILER": "trailer", "MOTORCYCLE": "motorcycle", "BICYCLE": "bicycle",
    "PEDESTRIAN": "pedestrian", "CONSTRUCTION_CONE": "traffic_cone",
}


def describe_pose(transform):
    x, y, z, w = Rotation.from_matrix(transform[:3, :3]).as_quat()
    return dict(rotation=[w, x, y, z], translation=transform[:3, 3].tolist())


class Av2Studio:
    def __init__(self, app, dataset, serialize, bridge):
        self.app, self.dataset, self.serialize = app, dataset, serialize
        self.bridge = bridge
        self.synthetic_assets = bridge.synthetic_assets if hasattr(bridge,"synthetic_assets") else SyntheticAssets(bridge)
        self.lock = RLock()
        self.snapshots = OrderedDict()
        app.NATIVE_DATASETS[NAME] = self
        app.core.READERS["av2"] = self.read_points
        app.core.GROUND_READERS["av2"] = self.ground

    @cached_property
    def index(self):
        frames = {}
        for name in self.dataset.logs:
            log = self.dataset.log(name)
            for sweep in log.sweeps:
                fid = f"{name}/{sweep}"
                boxes = []
                for source in log.boxes.get(sweep, ()):
                    pose = source["ego_from_box"]
                    yaw, pitch, roll = Rotation.from_matrix(pose[:3, :3]).as_euler("ZYX")
                    x, y, z = pose[:3, 3]
                    length, width, height = source["dimensions_m"]
                    boxes.append(dict(id=source["id"], label=source["label"], x=x, y=y, z=z,
                                      length=length, width=width, height=height, yaw=yaw, pitch=pitch, roll=roll,
                                      n_pts=source["point_count"], track=source["id"]))
                frames[fid] = dict(bin=f"av2:{fid}", group=name, native_ns=sweep, native_map=bool(log.map_path),
                                   ts=(sweep-next(iter(log.sweeps)))/1e9, boxes=boxes)
        return dict(name=NAME, adapter="av2", forward="x", _root=self.dataset.root, frames=frames,
                    synthetic_classes=list(self.synthetic_assets.catalog))

    def scene_index(self):
        return self.index

    @cached_property
    def synchronized_frames(self):
        eligible = []
        for fid, frame in self.index["frames"].items():
            log = self.dataset.log(frame["group"])
            try:
                for channel in log.images:
                    stamp = log.camera_timestamp(channel, frame["native_ns"], max_delta_ns=CAMERA_DELTA_NS)
                    log.pose(stamp)
                log.pose(frame["native_ns"])
            except ValueError:
                continue
            eligible.append(fid)
        return tuple(eligible)

    @cached_property
    def statistics(self):
        frames = self.index["frames"]
        classes = Counter(b["label"] for f in frames.values() for b in f["boxes"])
        return dict(name=NAME, frames=len(frames), scenes=len(self.dataset.logs), labels=sum(classes.values()),
                    classes=classes.most_common(), has_map=True, has_seg=False, native=True,
                    synthetic_capability="REVIEW_ONLY · Camera, placement và tia AV2 được đánh giá riêng")

    def summary(self):
        return self.statistics

    def brief(self):
        return {**self.statistics, "donors": {}, "meshes": self.app.mesh.names(),
                "has_pose": True, "locations": [], "desc_words": []}

    def read_points(self, _uri, frame):
        return self.dataset.log(frame["group"]).lidar(frame["native_ns"])[0]

    @lru_cache(maxsize=2)
    def scan(self, name, sweep):
        log = self.dataset.log(name)
        cloud, times = log.lidar(sweep)
        return cloud, times, log.ray_geometry(sweep,cloud,times)

    @lru_cache(maxsize=3)
    def map_in_ego(self, name, sweep):
        log = self.dataset.log(name)
        ego_from_city = np.linalg.inv(log.pose(sweep))
        return [transform(poly, ego_from_city) for poly in log.map_polygons()]

    @lru_cache(maxsize=3)
    def road_area(self, name, sweep):
        polygons = [poly[:, :2] for poly in self.map_in_ego(name, sweep) if len(poly) >= 3]
        return [(poly, [], poly.min(0), poly.max(0)) for poly in polygons]

    @lru_cache(maxsize=3)
    def crossings(self, name,sweep):
        log = self.dataset.log(name)
        if not log.map_path:
            return []
        layers = json.loads(log.map_path.read_text(encoding="utf-8"))
        invert = np.linalg.inv(log.pose(sweep))
        polygons = []
        for crossing in layers.get("pedestrian_crossings",{}).values():
            edges = [np.array([[p[k] for k in "xyz"] for p in crossing[key]]) for key in ("edge1","edge2")]
            if any(len(edge)<2 for edge in edges):
                continue
            a,b = edges
            if np.linalg.norm(a[0]-b[0])>np.linalg.norm(a[0]-b[-1]):
                b=b[::-1]
            xy=transform(np.r_[a,b[::-1]],invert)[:,:2]
            polygons.append((xy,[],xy.min(0),xy.max(0)))
        return polygons

    def ground(self, frame, cloud, boxes, **kwargs):
        radius = float(kwargs.get("r", 60.))
        size = int(2 * radius)
        mask = np.zeros((size, size), np.uint8)
        polygons = self.map_in_ego(frame["group"], frame["native_ns"])
        for polygon in polygons:
            vertices = np.rint((polygon[:, [1, 0]] + radius - .5) * 256).astype(np.int32)
            cv2.fillPoly(mask, [vertices], 1, shift=8)
        ground = self.app.core.Ground(cloud, boxes, masks=(mask.astype(bool), np.zeros_like(mask, bool)), **kwargs)
        area = self.road_area(frame["group"], frame["native_ns"])
        crossings = self.crossings(frame["group"],frame["native_ns"])
        directions=np.linspace(0,2*np.pi,8,endpoint=False)
        probes=np.column_stack((np.cos(directions),np.sin(directions)))*2.5
        def contains(polygons,xy):
            mask=np.zeros(len(xy),bool)
            for polygon,_,lo,hi in polygons:
                inside=(~mask & ((lo<=xy)&(xy<=hi)).all(axis=1))
                if inside.any():
                    mask[inside]=Polygon(polygon).contains_points(xy[inside])
            return mask
        ground.on_crossing = lambda xy: contains(crossings,xy)
        ground.on_native_road = lambda xy: contains(area,xy)
        def near_road_edge(xy):
            if not len(xy):
                return np.zeros(0,bool)
            across=ground.on_native_road((xy[:,None]+probes).reshape(-1,2)).reshape(len(xy),-1)
            return np.any(across!=ground.on_native_road(xy)[:,None],axis=1)
        ground.near_native_road_edge = near_road_edge
        ground.exact = lambda xy, pedestrian: (ground.on_crossing(xy) | near_road_edge(xy)
                                                if pedestrian else ground.on_native_road(xy))
        return ground

    @lru_cache(maxsize=2)
    def placement_scene(self, name,sweep):
        log=self.dataset.log(name)
        frame=self.index["frames"][f"{name}/{sweep}"]
        cloud,_,_=self.scan(name,sweep)
        return NativeScene(self,log,frame,cloud,self.ground(frame,cloud,frame["boxes"]))

    def play(self, query):
        policy = query.get("p2_policy", ["preserve"])[0]
        mode = query.get("mode", ["p1"])[0]
        if policy not in ("strict", "optimize") or mode!="p1" or query.get("p2_weather_from"):
            return self.preview(query)
        requested = int(self.app.num(query,"k",3,1,10))
        seed = int(self.app.num(query,"seed",42,0,1_000_000))
        q = dict(query)
        trials, best = [], None
        smallest = max(1, requested-2)
        attempts = [(requested,seed),(requested,seed+1),(smallest,seed+2)]
        selected = {canonical_class(label) for label in query.get("labels",[]) if label}
        if policy == "strict" and selected and selected <= SMALL_LAYOUT_FALLBACK_CLASSES:
            # Find a smaller fully validated arrangement when denser layouts
            # fail the camera checks. Never publish the partial RGB of a failed trial.
            attempts.extend((count,seed+3+offset) for offset,count in enumerate(range(smallest-1,0,-1)))
        for attempt,(trial_count, placement_seed) in enumerate(attempts):
            if attempt >= 3 and best is not None:
                break
            q["k"] = [str(trial_count)]
            view = self.preview(q,layout_seed=placement_seed)
            q.update(scene=[view["p1p2_scene"]],random_scene=["0"])
            token = view["p1p2_token"]
            with self.lock:
                report = self.report(token)
            coverage = report["camera_visible_objects"]
            applicable = report["synchronized"]
            trials.append(dict(count=report["synthetic_count"],rgb=coverage,synchronized=applicable,
                              reasons=report["coverage_failures"],layout_seed=placement_seed))
            if (policy=="optimize" or applicable) and (best is None or coverage>best[0]):
                # Keep this evaluated snapshot while trying the bounded alternatives.
                best = coverage, view, self.snapshots[token]
            if applicable and coverage==requested:
                break
        if best is None:
            view = self.preview({**q,"mode":["none"]})
        else:
            _,view,snap = best
            with self.lock:
                self.snapshots[view["p1p2_token"]] = snap
                self.snapshots.move_to_end(view["p1p2_token"])
                while len(self.snapshots)>4:
                    self.snapshots.popitem(last=False)
        snap = self.snapshots[view["p1p2_token"]]
        if best is not None:
            settings=list(snap["settings"])
            settings[3]=query.get("k",["3"])[0]
            snap["settings"]=tuple(settings)
        snap["layout_search"] = trials
        snap["requested_count"] = requested
        if "report" in snap:
            snap["report"].update(layout_search=trials,requested_count=requested)
        if best is None:
            view["stats"]["rejects"]["NO_SYNCHRONIZED_LAYOUT_IN_BUDGET"] = 1
        return view

    def preview(self, query, *, layout_seed=None):
        def arg(key, default=""):
            return query.get(key, [default])[0]

        start = time.perf_counter()
        requested = arg("mode", "p1")
        if requested not in ("none","p1","b0","manual"):
            raise ValueError("Invalid AV2 placement mode")
        frames = self.index["frames"]
        seed = int(self.app.num(query, "seed", 42, 0, 1_000_000))
        fid = arg("scene")
        if arg("random_scene") == "1":
            available = self.synchronized_frames or tuple(frames)
            other_logs = [key for key in available if frames[key]["group"] != frames[fid]["group"]]
            pool = other_logs or [key for key in available if key != fid]
            if pool:
                fid = pool[np.random.default_rng(seed).integers(len(pool))]
        frame = frames[fid]
        log = self.dataset.log(frame["group"])
        sweep = frame["native_ns"]
        options = self.app.weather_args(query)
        cloud, times, rays = self.scan(frame["group"],sweep)
        poses, assets, notes, rejected = [], {}, [], Counter()
        mesh_cloud, owners = cloud, np.zeros(len(cloud),np.uint8)
        scene = self.placement_scene(frame["group"],sweep) if requested!="none" else None
        ground = scene.g if scene else self.ground(frame,cloud,frame["boxes"])
        settings=(fid,requested,seed,arg("k","3"),tuple(query.get("labels",[])),arg("p2_mesh_asset"),arg("picks","[]"))
        source = None
        if arg("p2_weather_from"):
            source=self.snapshots.get(arg("p2_weather_from"))
            if source is None or source.get("settings")!=settings or source.get("diagnostic"):
                raise ValueError("AV2_LAYOUT_CHANGED_OR_EXPIRED")
        if requested in ("p1","b0","manual"):
            raw = json.loads(arg("picks","[]")) if requested=="manual" else []
            picks = []
            known = set()
            for index,item in enumerate(raw,1):
                x,y = float(item["x"]),float(item["y"])
                yaw = None if item.get("yaw") is None else float(item["yaw"])
                if not np.isfinite([x,y,yaw or 0]).all() or max(abs(x),abs(y))>60:
                    raise ValueError("AV2_MANUAL_POSE_OUT_OF_RANGE")
                identity = item.get("id",index)
                if type(identity) is not int or not 1<=identity<=255 or identity in known:
                    raise ValueError("AV2_INVALID_OR_DUPLICATE_OBJECT_ID")
                known.add(identity)
                picks.append(dict(x=x,y=y,yaw=yaw,id=identity,label=canonical_class(item.get("label")),
                                  asset=item.get("asset","")))
            labels = {canonical_class(label) for label in query.get("labels",[]) if label} if requested!="manual" else set()
            count = min(12,len(picks)) if requested=="manual" else int(self.app.num(query,"k",3,1,10))
            if source:
                poses,assets,mesh_cloud,owners,notes=(deepcopy(source["poses"]),source["assets"],source["mesh_cloud"],
                                                     source["owners"],deepcopy(source["notes"]))
            else:
                if requested=="manual":
                    labels = {pick["label"] for pick in picks}
                asset_name = arg("p2_mesh_asset") if requested!="manual" else ""
                bank = self.synthetic_assets.bank(explicit=requested=="manual" or bool(asset_name),
                                                  labels=labels,asset_name=asset_name) if count else {}
                poses, assets, mesh_cloud, owners, rejected, notes = select_layout(
                    scene,rays,bank,requested,picks,arg("p2_mesh_asset"),count,seed if layout_seed is None else layout_seed)
            if requested=="b0":
                # A physically gated mesh control, distinct from the nuScenes donor B0 algorithm.
                rejected["AV2_B0_USES_GEOMETRY_GATED_MESH_CONTROL"] += 1
        simulated_weather = {}
        road, moving = None, []
        if options["model"]=="rain":
            if options["wet"]:
                xy = mesh_cloud[:,:2]
                road = ground._lookup(ground.road,xy) & (np.abs(mesh_cloud[:,2]-ground.z(*xy.T))<.15)
            if options["spray"]:
                moving = self.moving_vehicles(fid)
        after, ids, provenance = apply_weather(self.app.weather,options,mesh_cloud,owners,rays,np.random.default_rng(seed),
                                               road=road,moving=moving,metrics=simulated_weather)
        rain = None
        if options["model"] == "rain":
            rain, _, _ = frame_state(log, sweep, seed, options["rate"])
            before_returns = after
            after,hits,claims = rain_returns(rain["rain"],cloud,before_returns,ids,provenance,rays,times,log.pose(sweep))
            rain.update(cloud=after, ids=ids, rain_before_returns=before_returns,rain_hits=hits,
                        rain_lidar_audit={"returns":claims}, av2_rays=(log,sweep,times,cloud,provenance))
        weather = dict(model=options["model"],**simulated_weather) if options["model"]!="none" else None
        boxes = [{**self.app.geom3(b, ground), "syn": False, "id": b["id"],"original_native_category":b["label"],
                  "n": b["n_pts"], "dist": round(self.app.rng_m(b), 1)} for b in frame["boxes"]]
        actual = set(np.unique(ids))-{0}
        if actual!={p["object_id"] for p in poses}:
            raise ValueError("AV2_WEATHER_REMOVED_ALL_RETURNS_FOR_AN_INSTANCE")
        for pose in poses:
            box = pose["box"]
            annotate_pose(pose,box["label"],NAME,fid,log.path.name,scene.ego,frame_timestamp_ns=str(sweep),
                          **mesh_sources(assets[pose["asset"]]))
            if requested=="manual" and raw[pose["index"]].get("track_uid"):
                pose["track_uid"]=str(raw[pose["index"]]["track_uid"])[:128]
            boxes.append({**self.app.geom3(box,ground),"syn":True,"id":pose["object_id"],
                          "pick":pose["index"],"mesh":True,"synthetic_category":box["label"],
                          "n":int((ids==pose["object_id"]).sum()),"dist":round(self.app.rng_m(box),1)})
        original = self.app.pack(cloud, ground, [])
        token = "av2-" + secrets.token_hex(16)
        if rain is not None:
            rain["info"]["token"] = token
        with self.lock:
            self.snapshots[token] = dict(log=log, sweep=sweep, cloud=cloud, ground=ground,
                                         seed=seed, options=options, rain=rain, after=after, ids=ids,
                                         scene=scene, poses=poses, assets=assets, mesh_cloud=mesh_cloud,
                                         owners=owners, mode=requested, fid=fid,settings=settings,notes=notes,
                                         placement_rejections=dict(rejected),
                                         requested_count=count if requested!="none" else 0)
            while len(self.snapshots) > 4:
                self.snapshots.popitem(last=False)
        view_ids = np.zeros(256,np.uint8)
        for i,pose in enumerate(poses,1):
            view_ids[pose["object_id"]] = i
        return dict(before=original, after=original if after is cloud else self.app.pack(after,ground,[],owners=view_ids[ids]),
                    boxes=boxes, real_before=[b for b in boxes if not b["syn"]], dropped=[], picks=notes, marks={},
                    blocks=self.app.blocks(cloud, ground.h, frame["boxes"]), zones=self.app.zones(ground),
                    p1p2_scene=fid, p1p2_token=token, forward_yaw=0.,
                    stats=dict(points_before=len(cloud), points_after=len(after), rejects=dict(rejected), weather=weather,
                               ms=round(1000*(time.perf_counter()-start))))

    def report(self, token):
        snap = self.snapshots[token]
        if "report" in snap:
            return snap["report"]
        log, sweep = snap["log"], snap["sweep"]
        cameras = {}
        for name in log.images:
            try:
                camera = log.camera(name, sweep, max_delta_ns=CAMERA_DELTA_NS)
                cameras[name] = dict(changed=False, width=camera["width"], height=camera["height"])
            except ValueError as exc:
                cameras[name] = dict(changed=False, unavailable=str(exc))
        records = []
        if snap["poses"]:
            for channel, row in cameras.items():
                if "unavailable" in row:
                    records.extend(dict(id=p["object_id"],camera=channel,status="CAMERA_UNAVAILABLE",
                                        reason=row["unavailable"]) for p in snap["poses"])
                    continue
                try:
                    *_, rendered = self.camera_buffers(token,channel)
                except (ValueError, OSError) as exc:
                    records.extend(dict(id=p["object_id"],camera=channel,status="RENDER_FAILED",
                                        reason=str(exc)) for p in snap["poses"])
                    continue
                row["changed"] = any(item.get("visible_pixels",0)>0 for item in rendered["records"])
                records.extend(dict(item,camera=channel) for item in rendered["records"])
        visible = {r["id"] for r in records if r.get("visible_pixels",0)}
        per_camera = {channel: dict.fromkeys(("visible", "partial", "fully_occluded", "out_of_view", "failed"), 0)
                      for channel in cameras}
        poses = {pose["object_id"]:pose for pose in snap["poses"]}
        for row in records:
            bucket, visibility = CAMERA_RESULTS[row["status"]]
            per_camera[row["camera"]][bucket] += 1
            pose = poses[row["id"]]
            row.update(object_id=row["id"], index=row["id"], asset=pose["asset"],
                       box=pose["box"], visibility_status=visibility,
                       occluded=bucket in ("partial", "fully_occluded"),
                       occlusion_fraction=(row.get("real_occluded_pixels",0)+row.get("synthetic_occluded_pixels",0))
                       / max(1,row.get("rendered_silhouette_pixels",0)),
                       truncated=bool(row.get("touches_image_edge") or row.get("near_plane_clipped_triangles")))
            row["class"] = pose["synthetic_category"]
        failures = [dict(id=r["id"],camera=r["camera"],reason=r.get("reason") or r["status"]) for r in records
                    if r["status"] in ("CAMERA_UNAVAILABLE","RENDER_FAILED","VISIBLE_WITH_UNCERTAIN_FOREGROUND")
                    or r.get("uncertain_foreground_pixels",0)]
        failures += [dict(id=p["object_id"],reason="NO_VISIBLE_PIXELS_IN_ANY_CAMERA") for p in snap["poses"]
                     if p["object_id"] not in visible]
        synchronized = bool(snap["poses"]) and not failures
        review_only_assets = [p["asset"] for p in snap["poses"] if self.synthetic_assets.catalog
                              [p["synthetic_category"]][p["asset"]]["status"]=="REVIEW_ONLY"]
        ready = not snap.get("diagnostic") and not review_only_assets and synchronized
        report = dict(cameras=cameras, native_dataset=NAME, weather=snap["options"], synthetic_count=len(snap["poses"]),
                    records=records, poses=snap["poses"], review_only=True, export_block_reason=EXPORT_REASON,
                    review_only_assets=review_only_assets,
                    camera_visible_objects=len(visible), export_review_allowed=ready, visual_qc="PENDING",
                    per_camera=per_camera, rendered_unique_objects=len(visible),
                    committed_by_class=dict(Counter(p["synthetic_category"] for p in snap["poses"])),
                    fully_occluded_object_camera_pairs=sum(c["fully_occluded"] for c in per_camera.values()),
                    errors=[], placement_rejections=snap.get("placement_rejections",{}),
                    geometry_status="PASS" if snap["poses"] else "NOT_VERIFIED", lidar_mapping=LIDAR_MAPPING_SOURCE,
                    synchronized=synchronized,coverage_failures=failures,layout_search=snap.get("layout_search",[]),
                    requested_count=snap.get("requested_count",len(snap["poses"])))
        snap["report"] = report
        return report

    def review(self, token, decision):
        report = self.report(token)
        if decision == "reject":
            report["visual_qc"] = "REJECTED"
        elif decision == "approve" and report["export_review_allowed"] and report["visual_qc"]!="REJECTED":
            report["visual_qc"] = "APPROVED_FOR_REVIEW"
        else:
            raise ValueError("AV2_EXPORT_REVIEW_GATE_FAILED")
        return {"visual_qc":report["visual_qc"]}

    def proof(self, token, channel):
        from sensor_proof import opencv_project

        snap = self.snapshots[token]
        camera, _, _, _, render = self.camera_buffers(token,channel)
        threshold = .12
        rows = []
        rigid = np.eye(4)
        rigid[:3,:3],rigid[:3,3] = camera["R"],camera["t"]
        for pose in snap["poses"]:
            ident = pose["object_id"]
            points = snap["after"][snap["ids"]==ident,:3]
            uv,z = opencv_project(points,rigid,camera["K"])
            safe = np.flatnonzero((z>.1) & np.isfinite(uv).all(axis=1))
            pixels = np.rint(uv[safe]).astype(int)
            inside = ((pixels>=0) & (pixels<[camera["width"],camera["height"]])).all(axis=1)
            idx,inside_pixels = safe[inside],pixels[inside]
            x,y = inside_pixels.T
            mask = (render["ids"][y,x]==ident) & (np.abs(render["depth"][y,x]-z[idx])<=threshold)
            matches = idx[mask]
            sample = int(matches[len(matches)//2] if len(matches) else idx[0] if len(idx) else 0)
            observed = np.rint(uv[sample]).astype(int) if len(matches) else None
            box = pose["box"]
            rows.append(dict(id=ident,lidar_xyz=points[sample],camera_xyz=transform(points[sample],rigid),
                             world_xyz=transform(points[sample],snap["scene"].ego),expected_uv=uv[sample] if z[sample]>.1 else None,
                             status="PASS" if len(matches) else "NOT_VERIFIED",observed_uv=observed,depth=z[sample],
                             observed_depth=render["depth"][observed[1],observed[0]] if len(matches) else None,
                             error_px=np.linalg.norm(observed-uv[sample]) if len(matches) else None,
                             projected=len(idx),matched=len(matches),asset=pose["asset"],sample_kind="lidar_point",
                             mesh_sha256=pose["mesh_sha256"], transform=pose["transform"],semantic_class=pose["synthetic_category"],
                             visibility_status=next(row["status"] for row in render["records"] if row["id"]==ident),
                             yaw=box["yaw"],pitch=box.get("pitch",0),roll=box.get("roll",0),scale=1.,
                             camera_timestamp_ns=str(camera["timestamp"]),lidar_timestamp_ns=str(snap["sweep"])))
        return dict(rows=rows,width=camera["width"],height=camera["height"],object_depth_tolerance_m=threshold,
                    calibration={"camera":{"K":camera["K"]}})

    def cvat(self, token):
        from mesh_cvat_annotations import object_occlusion, write_cvat

        report, snap = self.report(token), self.snapshots[token]
        if not report["export_review_allowed"] or report["visual_qc"]!="APPROVED_FOR_REVIEW":
            raise ValueError("AV2_EXPORT_REQUIRES_ALL_CAMERA_QC_AND_VISUAL_APPROVAL")
        poses = snap["poses"]
        boxes = [dict(box) for box in snap["scene"].frame["boxes"]]
        native_ids = {}
        for pose in poses:
            identity = pose["object_id"]
            annotation = dict(pose["box"],
                              occluded=object_occlusion([r for r in report["records"] if r["id"]==identity]))
            native_ids[identity] = len(boxes)
            boxes.append(annotation)
        with self.app.COMPUTE, tempfile.TemporaryDirectory(dir=self.app.RUNS) as folder:
            stage = Path(folder)
            cams = {}
            fid = str(snap["sweep"])
            for channel in report["cameras"]:
                camera, _, image, _, render = self.camera_buffers(token, channel)
                path = stage/(channel+".png")
                Image.fromarray(image).save(path)
                cams[channel] = {**camera,"path":str(path)}
                np.savez_compressed(stage/(channel+"_buffer.npz"),ids=render["ids"],depth=render["depth"])
            self.app.MEM[token] = snap["after"]
            try:
                ds = {"name":NAME,"frames":{fid:{"bin":"mem:"+token,"boxes":boxes}}}
                if write_cvat(self.app.tools.cvat,ds,stage,images={fid:cams})!=(1,len(boxes)):
                    raise ValueError("AV2_CVAT_COUNT_MISMATCH")
            finally:
                self.app.MEM.pop(token,None)
            with zipfile.ZipFile(stage/"task.zip") as task:
                for channel, cam in cams.items():
                    [entry] = [path for path in task.namelist() if path.endswith("_"+channel+".png")]
                    if task.read(entry)!=Path(cam["path"]).read_bytes():
                        raise ValueError("AV2_CVAT_RGB_MISMATCH")
                [pcd] = [path for path in task.namelist() if path.endswith(".pcd")]
                if task.read(pcd)!=self.app.tools.pcd_bytes(snap["after"]):
                    raise ValueError("AV2_CVAT_LIDAR_MISMATCH")
            info = dict(snapshot=token, annotation_ids=native_ids, training_export_allowed=False,
                        poses=poses, cameras=report["cameras"])
            with io.BytesIO() as stream:
                with zipfile.ZipFile(stream,"w",zipfile.ZIP_DEFLATED) as package:
                    for file in [stage/"task.zip",stage/"annotations.zip",*stage.glob("*_buffer.npz")]:
                        package.write(file,file.name)
                    package.writestr("review.json",json.dumps(self.serialize(info),ensure_ascii=False))
                return stream.getvalue()

    @lru_cache(maxsize=2)
    def camera_buffers(self, token, channel):
        snap = self.snapshots[token]
        log, sweep, options = snap["log"], snap["sweep"], snap["options"]
        camera = log.camera(channel, sweep, max_delta_ns=CAMERA_DELTA_NS)
        with Image.open(camera["path"]) as image:
            original = np.asarray(image.convert("RGB"))
        plate, mesh_depth = original, None
        image_data = dict(records=[], ids=np.zeros((1,1),np.uint8))
        if snap["poses"]:
            plate, mesh_depth, ids, records = rgb_layout(snap["scene"],snap["poses"],snap["assets"],
                camera,original,snap["after"],snap["ids"])
            changed = np.any(plate != original, axis=2)
            for row in records:
                if row.get("visible_pixels",0):
                    row["rgb_changed_pixels"] = int(np.count_nonzero((ids==row["id"]) & changed))
                    if not row["rgb_changed_pixels"]:
                        row.update(status="RENDER_FAILED", reason="RENDERED_MASK_WITHOUT_RGB_CONTRIBUTION",
                                   visible_pixels=0)
            image_data = dict(records=records,ids=ids,depth=mesh_depth)
        buffers = None
        if snap["rain"] is not None:
            rain = snap["rain"]
            rain["sensors"][1][channel] = camera
            buffers = {}
            moving = self.moving_vehicles(snap["fid"]) if options["spray"] else []
            rgb = weather_rgb(plate,camera,snap["cloud"],mesh_depth,options,snap["seed"],
                              ground=snap["ground"],boxes=moving,vehicles=self.app.weather.VEHICLES,
                              rain=rain["rain"],camera_sensor=camera,proof=buffers)
            buffers["binding"] = np.array([token,rain["rain"]["field_id"],channel,str(camera["timestamp"])])
        else:
            rgb = weather_rgb(plate,camera,snap["cloud"],mesh_depth,options,snap["seed"])
        return camera, original, rgb, buffers, image_data

    @lru_cache(maxsize=4)
    def neighbors(self, name, sweep):
        log = self.dataset.log(name)
        stamps = sorted(log.sweeps)
        i = stamps.index(sweep)
        nearby = [stamp for stamp in stamps[max(0,i-1):i+2] if stamp!=sweep and abs(stamp-sweep)<=150_000_000]
        return [(stamp,{row["id"]:transform(row["ego_from_box"][:3,3],log.pose(stamp))
                        for row in log.boxes.get(stamp,())}) for stamp in nearby]

    def moving_vehicles(self, fid):
        frame = self.index["frames"][fid]
        sweep,log = frame["native_ns"],self.dataset.log(frame["group"])
        ego = log.pose(sweep)
        observed = []
        boxes = frame["boxes"]
        neighbors = self.neighbors(log.path.name,sweep)
        for b in boxes:
            label = MOVING_VEHICLE_CATEGORIES.get(b["label"])
            if label not in self.app.weather.VEHICLES:
                continue
            center = transform(np.array([b[k] for k in "xyz"]),ego)
            motion = [(positions[b["id"]]-center)/((stamp-sweep)/1e9)
                      for stamp,positions in neighbors if b["id"] in positions]
            if not motion:
                continue
            velocity = np.mean(motion,axis=0)@ego[:3,:3]
            if 1. <= np.linalg.norm(velocity[:2]) <= 45.:
                yaw = np.arctan2(velocity[1],velocity[0])
                if abs((yaw-b["yaw"]+np.pi)%(2*np.pi)-np.pi)<np.pi/6:
                    observed.append(dict(b,label=label,moving=True))
        return observed

    @lru_cache(maxsize=6)
    def image(self, token, channel, kind):
        camera, original, rgb, _, rendered = self.camera_buffers(token, channel)
        if kind == "original":
            return camera["path"].read_bytes()
        if kind == "after":
            return jpeg(rgb) if rgb is not original else camera["path"].read_bytes()
        if kind == "overlay":
            rows = []
            for row in self.report(token)["records"]:
                if row["camera"] != channel or "roi_xyxy" not in row:
                    continue
                status = ("RENDERED_REVIEW_ONLY" if row.get("visible_pixels",0) else row["visibility_status"])
                rows.append({**row, "status":status})
            return jpeg(cuboid_overlay(rgb, rows, camera, include_failed=True, allow_clipped=True))
        if kind.startswith("layers-"):
            snap = self.snapshots[token]
            flags = kind[7:]
            if any(c not in "nsi" for c in flags):
                raise ValueError("Invalid RGB layer")
            output = rgb
            if "n" in flags:
                output = overlay(output,snap["cloud"],camera,snap["log"].boxes.get(snap["sweep"],[]),
                                 show_points=False)
            if "s" in flags:
                synthetic=[]
                for p in snap["poses"]:
                    box=p["box"]
                    matrix=np.eye(4)
                    matrix[:3,:3]=self.app.core.box_R(box)
                    matrix[:3,3]=[box[k] for k in "xyz"]
                    synthetic.append(dict(dimensions_m=[box[k] for k in ("length","width","height")],ego_from_box=matrix))
                output=overlay(output,snap["cloud"],camera,synthetic,show_points=False,box_color=(68,221,245))
            if "i" in flags:
                output=output.copy()
                for row in rendered["records"]:
                    y,x=np.where(rendered["ids"]==row["id"])
                    if not len(x):
                        continue
                    a,b=(int(x.min()),int(y.min())),(int(x.max()),int(y.max()))
                    cv2.rectangle(output,a,b,(127,241,138),2)
                    cv2.putText(output,str(row["id"]),a,cv2.FONT_HERSHEY_SIMPLEX,.55,(127,241,138),2)
            return jpeg(output)
        raise ValueError("Invalid RGB image kind")

    def rain_layers(self, token):
        snap=self.snapshots[token]
        rain=snap["rain"]
        if rain is None:
            return dict(particles=[],returns=[],field_id=None)
        field=rain["rain"]
        ego=snap["log"].pose(snap["sweep"])
        position=transform(field["xyz"],np.linalg.inv(ego))
        velocity=field["velocity"]@ego[:3,:3]
        end=position+velocity*.008
        ground=snap["ground"]
        for p in (position,end):
            p[:,2]-=ground.z(p[:,0],p[:,1])
        from av2_rays import verify_rain
        integrity=verify_rain(rain)
        returns=[]
        for ident,row in integrity["rows"].items():
            if row["lidar_status"]!="PASS":
                continue
            ray=np.array([row["lidar_origin_xyz"],row["lidar_return_xyz"]])
            ray[:,2]-=ground.z(ray[:,0],ray[:,1])
            returns.append(dict(id=ident,head=row["lidar_head"],origin=ray[0],hit=ray[1]))
        return dict(particles=np.c_[position,end],returns=returns,field_id=field["field_id"])

    def rain_proof(self, token, channel, control):
        snap = self.snapshots[token]
        if snap["rain"] is None:
            return dict(status="NOT_VERIFIED", reason="Chọn thời tiết Mưa", rows=[])
        if control in ("lidar_xyz","swapped_origins") and not snap["rain"]["rain_hits"]:
            return dict(status="NOT_VERIFIED",reason="NO_SIMULATED_RETURN_TO_CORRUPT",rows=[])
        camera, _, _, buffers, rendered = self.camera_buffers(token, channel)
        if control == "replay":
            other = self.camera_buffers.__wrapped__(self,token,channel)[3]
            exact = {k: np.array_equal(v, other[k]) for k, v in buffers.items()}
            return dict(status="PASS" if all(exact.values()) else "FAIL", exact=exact)
        if control not in ("correct", "intrinsics", "extrinsics", "timestamp", "depth", "id","lidar_xyz","swapped_origins"):
            raise ValueError("Invalid rain control")
        mesh = (rendered["ids"],rendered["depth"]) if "depth" in rendered else None
        result = audit_camera(None, channel, snap["rain"], control, native_buffer=encode(buffers),native_mesh=mesh)
        calibration = result.get("calibration")
        if calibration:
            calibration["camera"] = {k: v for k, v in camera.items() if k != "path"}
            calibration["camera"]["timestamp"] = str(camera["timestamp"])
            calibration["lidar"] = {**calibration["lidar"], "timestamp": str(snap["sweep"])}
            log = snap["log"]
            calibration["native_dataset"] = NAME
            calibration["camera"]["calibrated_sensor"] = describe_pose(log.extrinsics[channel])
            calibration["camera"]["ego_pose"] = describe_pose(log.pose(camera["timestamp"]))
            calibration["lidar"]["ego_pose"] = describe_pose(log.pose(snap["sweep"]))
            calibration["lidar"]["heads"] = {name: describe_pose(log.extrinsics[name])
                                              for name in ("up_lidar", "down_lidar")}
        if result.get("rows"):
            local = np.asarray([row["lidar_xyz"] for row in result["rows"]])
            offsets = local[:, 2] - snap["ground"].z(local[:, 0], local[:, 1])
            for row, relative_z in zip(result["rows"], offsets):
                row["display_z_above_ground_m"] = relative_z
            for key in ("lidar_origin_xyz","lidar_return_xyz"):
                rows = [row for row in result["rows"] if row.get(key) is not None]
                if rows:
                    xyz = np.array([row[key] for row in rows])
                    xyz[:,2] -= snap["ground"].z(xyz[:,0],xyz[:,1])
                    for row, point in zip(rows,xyz):
                        row["display_"+key] = point
        result["cross_sensor_status"] = ("FAIL" if result.get("status")=="FAIL" else
                                         "PASS" if result.get("cross_sensor_matches") else "NOT_VERIFIED")
        return result

    def rain_diagnostic(self, source_token, channel, rate):
        from sensor_proof import opencv_project

        source = self.snapshots[source_token]
        if source.get("diagnostic"):
            raise ValueError("Select a working scene snapshot")
        key = (source_token,channel,rate)
        for token, snapshot in reversed(self.snapshots.items()):
            if snapshot.get("diagnostic_key") == key:
                return dict(token=token,source_token=source_token,mode="controlled",
                            generated=len(snapshot["rain"]["rain"]["xyz"]))
        log, sweep = source["log"],source["sweep"]
        camera = log.camera(channel,sweep,max_delta_ns=CAMERA_DELTA_NS)
        cloud,times,rays = self.scan(log.path.name,sweep)
        origins,dirs,ranges,valid = rays
        ego = log.pose(sweep)
        rain,options,_ = frame_state(log,sweep,source["seed"],rate)
        velocity = np.array([.65,.22,-5.])
        owners = source["owners"]
        trial = np.flatnonzero(valid & (owners==0) & (ranges>12))
        local_hit = origins[trial]+(ranges[trial]*.38)[:,None]*dirs[trial]
        reference_xyz = transform(local_hit,ego)-(times[trial]-sweep)[:,None]/1e9*velocity
        now = reference_xyz+(camera["timestamp"]-sweep)/1e9*velocity
        uv,z = opencv_project(now,np.linalg.inv(camera["world"]),camera["K"])
        inside = ((uv > [.2*camera["width"],.2*camera["height"]]) &
                  (uv < [.8*camera["width"],.8*camera["height"]])).all(axis=1)
        used, chosen = set(), []
        for head in (0,1):
            count = 0
            for i in np.flatnonzero(inside & (z>3) & (z<14) & (cloud[trial,4]//32==head)):
                tile = tuple((uv[i]//60).astype(int))
                if tile in used:
                    continue
                chosen.append(i); used.add(tile); count += 1
                if count==8:
                    break
        if not chosen:
            raise ValueError("AV2_NO_VISIBLE_CONTROLLED_BEAMS")
        field = rain["rain"]
        field.update(xyz=reference_xyz[chosen],local=transform(reference_xyz[chosen],np.linalg.inv(ego)),
                     velocity=np.broadcast_to(velocity,(len(chosen),3)).copy(),diameter=np.full(len(chosen),.003),
                     controlled=True,field_id=hashlib.sha256((field["field_id"]+channel+"/dual-control").encode()).hexdigest())
        source_indices = np.arange(len(cloud))
        mesh_cloud = source["mesh_cloud"]
        final, hits, claims = rain_returns(field,cloud,mesh_cloud,owners,source_indices,rays,times,ego)
        token = "av2-"+secrets.token_hex(16)
        rain.update(info={"token":token},rain_before_returns=mesh_cloud,ids=owners,cloud=final,rain_hits=hits,
                    rain_lidar_audit={"returns":claims}, av2_rays=(log,sweep,times,cloud,source_indices))
        self.snapshots[token] = {**source,"rain":rain,"after":final,"ids":owners,"options":options,"diagnostic":True,
                                 "diagnostic_key":key}
        self.snapshots[token].pop("report",None)
        while len(self.snapshots)>4:
            self.snapshots.popitem(last=False)
        return dict(token=token,source_token=source_token,mode="controlled",generated=len(chosen))

    def rain_export(self, token, channel):
        snap = self.snapshots[token]
        if snap["rain"] is None:
            raise ValueError("Snapshot has no rain field")
        camera, _, _, buffers, _ = self.camera_buffers(token, channel)
        record = self.rain_proof(token, channel, "correct")
        native = snap["rain"]["av2_rays"]
        files = {"rain.npz": encode(buffers), "lidar.npz": encode(dict(original=snap["cloud"],cloud=snap["after"],
                    acquisition_ns=native[2],source_indices=native[4],instance_ids=snap["ids"])),
                 "rain_field.npz": encode({k: np.asarray(v) for k, v in snap["rain"]["rain"].items()}),
                 "audit.json": json.dumps(self.serialize(record), ensure_ascii=False).encode("utf-8"),
                 "original.jpg": camera["path"].read_bytes(), "rain.jpg": self.image(token, channel, "after")}
        manifest = {"token": token, "camera": channel, "dataset": NAME, "training_export": False,
                    "cross_sensor_status": record["cross_sensor_status"], "sha256": {
                        k: hashlib.sha256(v).hexdigest() for k, v in files.items()}}
        with io.BytesIO() as stream:
            with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
                for name, blob in files.items():
                    archive.writestr(name, blob)
                archive.writestr("manifest.json", json.dumps(manifest))
            return stream.getvalue()

    def buffer_image(self, token, channel, kind):
        _, _, _, buffers, _ = self.camera_buffers(token, channel)
        if buffers is None:
            raise ValueError("NO_TIMESTAMPED_RAIN")
        if kind == "ids":
            ids = buffers["ids"]
            pixels = np.stack([(ids*k)%251 for k in (37,71,131)], axis=-1).astype(np.uint8)
        elif kind == "depth":
            depth = buffers["depth"]
            pixels = np.where(np.isfinite(depth), 255-np.clip(depth*10,0,254), 0).astype(np.uint8)
        elif kind == "rain":
            pixels = buffers["streak_intensity"]
        else:
            raise ValueError("Invalid buffer kind")
        with io.BytesIO() as stream:
            Image.fromarray(pixels).save(stream, format="PNG")
            return stream.getvalue()
