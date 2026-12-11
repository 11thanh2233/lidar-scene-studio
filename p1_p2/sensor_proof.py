"""Timestamped nuScenes sampling and independent RGB buffer observations."""
from functools import lru_cache
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation
from PIL import Image


def rigid(row):
    w,x,y,z = row["rotation"]
    result = np.eye(4)
    result[:3,:3] = Rotation.from_quat([x,y,z,w]).as_matrix()
    result[:3,3] = row["translation"]
    return result


@lru_cache(maxsize=2)
def metadata(root):
    def table(name,key):
        return {row[key]:row for row in json.loads((root/f"{name}.json").read_text(encoding="utf8"))}
    return table("sample_data","filename"),table("calibrated_sensor","token"),table("ego_pose","token")


def calibration(frame):
    laser = Path(frame["bin"])
    root = laser.parents[2]/"v1.0-mini"
    if not (root/"sample_data.json").is_file():
        return None
    samples,calibrated,ego = metadata(root)
    def sensor(path):
        relative = path.relative_to(path.parents[2]).as_posix()
        obs = samples.get(relative)
        if obs is None:
            return None
        cal = calibrated[obs["calibrated_sensor_token"]]
        pose = ego[obs["ego_pose_token"]]
        return dict(timestamp=obs["timestamp"],world=rigid(pose)@rigid(cal),
                    K=np.asarray(cal["camera_intrinsic"]),sample_data_token=obs["token"],
                    calibrated_sensor=cal,ego_pose=pose)
    lidar = sensor(laser)
    cameras = {name:sensor(Path(cam["path"])) for name,cam in frame["cams"].items()}
    return (lidar,cameras) if lidar else None


def rainfall(lidar, rate, seed):
    rng = np.random.default_rng(seed)
    count = min(6000, int(rate*70))
    local = rng.uniform([-20,-20,-1.2],[20,20,6],size=(count,3))
    diameter = np.clip(rng.exponential(.0009,count)+.0002,.0002,.005)
    velocity = np.c_[np.full(count,.65),np.full(count,.22),-np.clip(3+1400*diameter,3,9)]
    transform = lidar["world"]
    return dict(xyz=local@transform[:3,:3].T+transform[:3,3],local=local,
                diameter=diameter,velocity=velocity,timestamp=lidar["timestamp"],seed=seed)


def rain_field(lidar, frame, scene, weather, seed):
    rain = rainfall(lidar,weather["rate"],seed)
    if lidar.get("timestamp_hz") == 1_000_000_000:
        stamp = lidar["timestamp"]
        identity = dict(frame=frame,scene=scene,reference_timestamp_ns=stamp,
                        seed=seed,weather=weather,revision=1)
        return dict(rain, identity=identity,
                    field_id=hashlib.sha256(json.dumps(identity,sort_keys=True,separators=(",",":")).encode()).hexdigest(),
                    validity_ns=[stamp-250_000_000,stamp+250_000_000])
    identity = dict(frame=frame,scene=scene,reference_timestamp_us=lidar["timestamp"],
                    seed=seed,weather=weather,revision=1)
    return dict(rain,identity=identity,field_id=hashlib.sha256(
        json.dumps(identity,sort_keys=True,separators=(",",":")).encode()).hexdigest(),
        # Keyframe-local field, with enough time for the six camera exposures.
        validity_us=[lidar["timestamp"]-250000,lidar["timestamp"]+250000])


def camera_particle_state(rain,camera):
    seconds = (camera["timestamp"]-rain["timestamp"])/camera.get("timestamp_hz",1e6)
    xyz = rain["xyz"]+seconds*rain["velocity"]
    world_camera = np.linalg.inv(camera["world"])
    return xyz,world_camera


def opencv_project(xyz,transform,K):
    rvec,_ = cv2.Rodrigues(transform[:3,:3])
    uv,_ = cv2.projectPoints(np.ascontiguousarray(xyz,dtype=np.float64),rvec,transform[:3,3].copy(),K,None)
    return uv[:,0],xyz@transform[2,:3]+transform[2,3]


def controlled_field(field, sensors, original, width, height):
    """A bounded fixture on recorded beam directions, for diagnostics only."""
    lidar,cameras = sensors
    camera = cameras["CAM_FRONT"]
    local = original[:,:3]*.25
    world = local@lidar["world"][:3,:3].T+lidar["world"][:3,3]
    velocity = np.array([.65,.22,-5.])
    timed = world+(camera["timestamp"]-lidar["timestamp"])*1e-6*velocity
    uv,z = opencv_project(timed,np.linalg.inv(camera["world"]),camera["K"])
    pool = np.flatnonzero((z>3)&(z<9)&(uv[:,0]>width*.15625)&(uv[:,0]<width*.84375)&
                          (uv[:,1]>height/6)&(uv[:,1]<height*5/6))
    chosen,tiles = [],set()
    for i in pool:
        tile = tuple((uv[i]//40).astype(int))
        if tile in tiles:
            continue
        tiles.add(tile)
        chosen.append(i)
        if len(chosen)==16:
            break
    return dict(field,field_id=hashlib.sha256((field["field_id"]+"/controlled").encode()).hexdigest(),
                xyz=world[chosen],local=local[chosen],diameter=np.full(len(chosen),.003),
                velocity=np.broadcast_to(velocity,(len(chosen),3)).copy(),controlled=True)


def physical_rain_returns(rain, cloud, owners, audit=None, *, reference=None,
                          initial_radius_m=0., full_divergence_rad=0.):
    """Sparse geometric first-hit model. Legacy statistical clutter keeps no Rain ID."""
    original,source_indices = reference if reference is not None else (cloud,np.arange(len(cloud)))
    ranges = np.linalg.norm(original[:,:3],axis=1)
    valid = np.flatnonzero(ranges>1)
    if not len(valid) or not len(rain["local"]):
        return {}
    centers = rain["local"]
    distance = np.linalg.norm(centers,axis=1)
    tree = cKDTree(original[valid,:3]/ranges[valid,None])
    _,index = tree.query(centers/np.maximum(distance[:,None],1e-9))
    rays = valid[index]
    # Exact perpendicular distance and forward range along the selected ray.
    directions = original[rays,:3]/ranges[rays,None]
    along = np.einsum("ij,ij->i",centers,directions)
    perpendicular = np.linalg.norm(centers-along[:,None]*directions,axis=1)
    beam_radius = initial_radius_m+np.maximum(along,0)*np.tan(full_divergence_rad/2)
    angular = perpendicular<=rain["diameter"]/2+beam_radius
    intersects = angular&(along>1)
    front = along+.05<ranges[rays]
    output_map = np.full(len(original),-1,dtype=int)
    # Select the nearest currently surviving output on each recorded ray.
    output_ranges = np.linalg.norm(cloud[:,:3],axis=1)
    for output in np.argsort(output_ranges)[::-1]:
        output_map[source_indices[output]]=output
    output = output_map[rays]
    survived = output>=0
    protected = survived & (owners[np.maximum(output,0)]!=0)
    output_front = survived & (along+.05<output_ranges[np.maximum(output,0)])
    hits = np.flatnonzero(intersects&front&output_front&~protected)
    reasons = np.full(len(centers),"ANGULAR_MISS",dtype="<U32")
    reasons[angular&~intersects]="INVALID_RANGE"
    reasons[intersects&~front]="BEHIND_FIRST_SURFACE"
    reasons[intersects&front&~survived]="NO_SURVIVING_RAY"
    reasons[intersects&front&survived&~output_front]="BEHIND_WEATHER_RETURN"
    reasons[intersects&front&protected]="PROTECTED_OBJECT_RAY"
    reasons[hits]="COMPETING_FIRST_RETURN"
    if audit is not None:
        audit.update(generated=len(centers),angular_misses=int((~angular).sum()),
                     intersections=int(intersects.sum()),behind_first_return=int((intersects&~front).sum()),
                     protected_object_rays=int((intersects&front&protected).sum()),returns=[],
                     beam=dict(initial_radius_m=initial_radius_m,full_divergence_rad=full_divergence_rad,
                               calibrated_detection_probability=None))
    matched = {}
    seen = set()
    for i in sorted(hits,key=lambda j:along[j]):
        ray = int(output[i])
        if ray in seen:
            continue
        seen.add(ray)
        reasons[i]="GEOMETRIC_RETURN"
        if audit is not None:
            audit["returns"].append(dict(id=int(i+1),ray_index=ray,original_ray_index=int(rays[i]),
                                         ray_direction=directions[i].tolist(),
                                         previous_range_m=float(ranges[rays[i]]),range_m=float(along[i]),
                                         perpendicular_m=float(perpendicular[i])))
        cloud[ray,:3] = along[i]*directions[i]
        cloud[ray,3] = 0
        matched[int(i+1)] = ray
    if audit is not None:
        labels,counts=np.unique(reasons,return_counts=True)
        audit["rejections"] = {k:int(v) for k,v in zip(labels,counts)}
        audit["particles"] = dict(ray_index=rays,direction=directions,perpendicular_m=perpendicular,
                                  forward_range_m=along,radius_m=rain["diameter"]/2,
                                  surface_range_m=ranges[rays],reason=reasons)
    return matched


def proof_rows(folder, channel, snap, report, sensors, *, include_rain=True):
    if not sensors or not sensors[1].get(channel):
        return dict(status="NOT_VERIFIED", rows=[])
    lidar,cameras = sensors
    camera = cameras[channel]
    camera_from_world = np.linalg.inv(camera["world"])
    camera_from_lidar = camera_from_world @ lidar["world"]
    K = camera["K"]
    mask = np.asarray(Image.open(folder/"mask.png"))
    height,width = mask.shape
    rows = []
    depth_tolerance_m = .12
    def observation(kind,identity,xyz,uv,z,pixel=None,observed_depth=None,**extra):
        if kind=="object":
            world = xyz@lidar["world"][:3,:3].T+lidar["world"][:3,3]
            camera_xyz = xyz@camera_from_lidar[:3,:3].T+camera_from_lidar[:3,3]
            record = next((r for r in report["records"] if r["camera"]==channel and r["object_id"]==identity),{})
            extra.setdefault("sample_kind","lidar_point")
            extra.update(world_xyz=world,camera_xyz=camera_xyz,
                         visibility_status=record.get("visibility_status","NOT_VERIFIED"))
            if snap.get("manual_mesh"):
                pose = next(p for p in snap["info"]["poses"] if p["object_id"]==identity)
                extra.update(semantic_class=pose["box"]["label"], mesh_sha256=pose["mesh_sha256"],
                             source_glb=pose["source_glb"], transform=pose["transform"],
                             yaw=pose["box"]["yaw"], pitch=pose["pitch"], roll=pose["roll"], scale=pose["scale"],
                             ground=pose["ground"])
        return dict(kind=kind,id=identity,xyz=xyz,expected_uv=uv,depth=z,observed_uv=pixel,
                    observed_depth=observed_depth,error_px=float(np.linalg.norm(pixel-uv)) if pixel is not None else None,
                    camera_timestamp_us=camera["timestamp"],lidar_timestamp_us=lidar["timestamp"],**extra)

    depth_path = folder/"depth.npz"
    if depth_path.is_file():
        with np.load(depth_path) as stored:
            depth = stored["visible_depth_m"]
        for pose in snap["info"]["poses"]:
            identity = pose["object_id"]
            cloud = snap["cloud"][snap["ids"]==identity,:3]
            if not len(cloud):
                continue
            uv,z = opencv_project(cloud,camera_from_lidar,K)
            x,y = np.rint(uv).astype(int).T
            in_view = np.flatnonzero((z>.1)&(x>=0)&(x<width)&(y>=0)&(y<height))
            matches = []
            for i in in_view:
                u,v = x[i],y[i]
                if mask[v,u]==identity and abs(depth[v,u]-z[i])<=depth_tolerance_m:
                    matches.append(i)
            if matches:
                errors = np.linalg.norm(uv[matches]-np.column_stack((x[matches],y[matches])),axis=1)
                i = matches[int(np.argsort(errors)[len(errors)//2])]
                rows.append(observation("object",identity,cloud[i],uv[i],z[i],np.array([x[i],y[i]]),
                                        float(depth[y[i],x[i]]),status="PASS",matched=len(matches),
                                        projected=len(in_view),lidar_xyz=cloud[i],asset=pose["asset"],
                                        mean_px=float(np.mean(errors)),p95_px=float(np.percentile(errors,95))))
            else:
                i = int(in_view[0]) if len(in_view) else 0
                rec = next((r for r in report["records"] if r["camera"]==channel and
                            r["object_id"]==identity),{})
                status = "FAIL" if rec.get("status")=="NOT_RENDERED" else (
                    "NOT_VISIBLE" if not len(in_view) or rec.get("occluded") and not rec.get("visible_pixels")
                    else "NOT_VERIFIED")
                rows.append(observation("object",identity,cloud[i],uv[i],z[i],status=status,
                                        matched=0,projected=len(in_view),lidar_xyz=cloud[i],asset=pose["asset"]))
    else:
        for pose in snap["info"]["poses"]:
            b = pose["box"]
            xyz = np.array([b["x"],b["y"],b["z"]])
            uv,z = opencv_project(xyz[None],camera_from_lidar,K)
            rec = next((r for r in report["records"] if r["camera"]==channel and
                        r["object_id"]==pose["object_id"]),{})
            status = "FAIL" if rec.get("status")=="NOT_RENDERED" else "NOT_VISIBLE"
            rows.append(observation("object",pose["object_id"],xyz,uv[0],z[0],status=status,
                                    lidar_xyz=xyz,asset=pose["asset"],sample_kind="cuboid_center"))

    rain_path = folder/"rain.npz"
    rain_status = None
    verified_returns = 0
    if include_rain and rain_path.is_file() and snap.get("rain") is not None:
        # Keep the compact object panel on the same integrity gate as Rain Lab.
        from rain_audit import audit_camera
        rain_check = audit_camera(folder,channel,snap)
        rain_status = rain_check["status"]
        verified_returns = rain_check.get("lidar_verified",0)
        rain_rows = rain_check["rows"]
        highlighted = {r["id"] for r in rain_rows if r["lidar_status"]!="NOT_DETECTED"}
        highlighted.update([r["id"] for r in rain_rows if r["visible_pixels"]][:24])
        for r in rain_rows:
            if r["id"] in highlighted:
                status = ("FAIL" if rain_status=="FAIL" else r["status"])
                rows.append(observation(
                    "rain",r["id"],r["world_camera_xyz"],np.asarray(r["expected_uv"]),
                    r["expected_depth_m"],r["observed_uv"],r.get("observed_depth_m"),
                    status=status,lidar_xyz=r["lidar_xyz"],
                    simulated_lidar_return=r["lidar_status"]=="PASS",cross_sensor=r["cross_sensor"],
                    diameter_m=r["diameter_m"],velocity_mps=r["velocity"],seed=snap["rain"]["seed"]))

    return dict(status="NOT_VERIFIED",
                width=width,height=height,rows=rows,rain_status=rain_status,simulated_rain_returns=verified_returns,
                object_depth_tolerance_m=depth_tolerance_m,
                calibration=dict(lidar=lidar,camera=camera,camera_from_lidar=camera_from_lidar))
