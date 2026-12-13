"""Opt-in mixed-truck snapshots for Random P1. These tokens cannot be exported."""
from collections import Counter, OrderedDict
from functools import partial
from itertools import chain
from pathlib import Path
import json
import shutil
import secrets
import threading
import time
import tempfile
import zipfile

import numpy as np
from PIL import Image

import p2_render as p2
from p1p2 import CAMERAS, array_hash, clean, read, require, write
from phase2a_diagnostic import Scene, lane_pose_hypotheses
from phase2b_validate import raycast_scene, render_camera
from phase2c_asset import Candidate, asset_path
from phase2c_benchmark import revalidate
from phase2c_cycles_compare import BASE
from phase2c_cycles_review import render_color
from phase2c_material import camera_appearance
from phase2c_foreground_depth import clip_with_depth, load_evidence
from phase2c_layouts import BLOCKED_TRUCKS, TRUCK, best_layouts, prioritize_road_poses
from fuel_components import fuel_component_bounds, fuel_component_annotations
from mesh_cvat_annotations import object_occlusion, write_cvat
from mesh_weather import RENDER_VERSION, weather_rgb, weather_scan


def save_npz(path, **arrays):
    """np.savez_compressed with the fastest deflate level: the same arrays, read back by np.load as before.
    The snapshot preview writes these for six cameras on every placement, and level 6 was a third of that time."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
        for name, value in arrays.items():
            with archive.open(name+".npy", "w", force_zip64=True) as stream:
                np.lib.format.write_array(stream, np.asanyarray(value), allow_pickle=True)
from sensor_proof import calibration, rain_field, controlled_field, physical_rain_returns, proof_rows
from rain_audit import audit_camera, export_snapshot, rain_replay


VISIBLE = ("VISIBLE_RENDERED","PARTIALLY_OCCLUDED","VISIBLE_WITH_UNCERTAIN_FOREGROUND")
PREFIX = "mesh-review-"
PEDESTRIAN_GROUP = "Fabienne_Percy_001"


class MeshReview:
    def __init__(self,bridge,blender,config=TRUCK):
        self.config = config
        require(blender.is_file(),"Blender executable unavailable")
        self.bridge, self.app, self.blender = bridge, bridge.app, blender
        self.root = bridge.root/("mesh_review" if config.label=="truck" else "mesh_review_"+config.label)
        self.root.mkdir()
        self.textures = BASE/"cycles_integration/textures"
        self.frames = {row["fid"]:row for row in read(BASE.parent/"phase2a/audit.json")
                       if row["label"]==config.label and row["physical_grid"]["valid_poses"]}
        self.assets = {}
        self.bank = {}
        self.review_assets = {"Fuel_Truck","French_Delivery_Van",PEDESTRIAN_GROUP}
        manifest = read(BASE/"asset_manifest.json")
        for name in config.assets:
            row = manifest[name]
            details = dict(sha256=row["sha256"], dimensions_m=row["dimensions_native_m"],
                           training_export_allowed=False, source_class=row["class_mapping"])
            self.bank[name] = details
            try:
                asset = Candidate(asset_path(row["path"]))
                require(asset.sha256==row["sha256"], "ASSET_SHA256_MISMATCH")
                require(asset.license_sha256==row["license_sha256"], "ASSET_LICENSE_SHA256_MISMATCH")
                require(row["integration"]["review_only"] and not row["integration"]["training_export_allowed"]
                        and np.allclose(asset.size,row["dimensions_native_m"]), "ASSET_REVIEW_APPROVAL_MISMATCH")
                require(name=="Fuel_Truck" or not asset.rejected, ", ".join(asset.rejected))
            except (OSError, KeyError, ValueError) as exc:
                details.update(status="BLOCKED",reasons=[str(exc)])
                continue
            self.assets[name] = asset
            details.update(status="REVIEW_ONLY" if name in self.review_assets else "SYNC_REVIEW_AVAILABLE",reasons=[])
            if name=="Fuel_Truck":
                self.fuel_bounds,ambiguous = fuel_component_bounds(asset)
                details.update(wheel_contacts=len(asset.contacts),unassigned_hitch_triangles=ambiguous,
                               annotation="RIGID_TRACTOR_TRAILER_ASSEMBLY_WITH_COMPONENT_CUBOIDS")
        for name,reasons in (BLOCKED_TRUCKS.items() if config.label=="truck" else ()):
            self.bank[name] = dict(status="BLOCKED",reasons=list(reasons),dimensions_m=None,
                                   training_export_allowed=False,source_class=None)
        self.lock = threading.RLock()
        self.cycles_lock = threading.Lock()
        self.snapshots = OrderedDict()
        self.rain_diagnostics = OrderedDict()
        self.last_scene = None

    def prune_snapshots(self):
        pinned = {s["source_token"] for s in self.rain_diagnostics.values()}
        while len(self.snapshots)>8:
            self.snapshots.pop(next(t for t in self.snapshots if t not in pinned))

    def render_layout_camera(self, scene, fid, channel, assets, poses, cloud, ids, inputs):
        cam = scene.frame["cams"][channel]
        if channel not in inputs:
            plate = p2.rgb(cam["path"])
            evidence = load_evidence(BASE/"truck_completion/foreground",fid,channel,cam["path"])
            inputs[channel] = plate,evidence
        plate,evidence = inputs[channel]
        appearance = {name:camera_appearance(scene,assets[name],poses,cam,plate)
                      for name in sorted({p["asset"] for p in poses})}
        for shader in appearance.values():
            shader.clip_foreground = partial(clip_with_depth,evidence=evidence)
        output = render_camera(scene,assets,poses,cam,plate,cloud,ids,appearance)
        require(set(np.unique(output[2])) - {0} == {r["id"] for r in output[4] if r["status"] in VISIBLE},
                "MESH_INSTANCE_MASK_MISMATCH")
        require(np.array_equal(np.isfinite(output[1]),output[2]>0),"Mesh mask/depth mismatch")
        return output,next(iter(appearance.values())),evidence

    def play(self,q):
        import core
        import maps
        sig = self.bridge.signature(q)
        fid = sig["scene"]
        require(sig["mode"]=="p1" and sig["p2_policy"]=="mesh_review","Random P1 mesh review required")
        # Any dataset whose frame carries the six nuScenes cameras (nusc.json, nusc_plus.json, ...).
        frame = self.app.get_ds(sig["dataset"])["frames"].get(fid) or {}
        require(set(frame.get("cams") or ()) >= set(CAMERAS),
                "Bộ dữ liệu này không có đủ sáu ảnh camera ở khung đang chọn, nên không ghép RGB được.")
        require(sig["labels"]==[self.config.label],"Chọn đúng lớp cho thử nghiệm mesh.")
        weather = sig["weather"]
        delete = q.get("p2_mesh_delete",["0"])[0]=="1"
        # "Mesh review hiện hỗ trợ một truck.")
        strict = q.get("p2_mesh_camera_policy",["review"])[0]=="strict"
        selected_asset = q.get("p2_mesh_asset",[""])[0]
        anchor = q.get("p2_mesh_pose",[""])[0]
        with self.lock,self.app.COMPUTE:
            self.bridge.check_preview()
            started = time.perf_counter()
            if self.last_scene is None or self.last_scene[0]!=fid:
                scene = Scene(core,self.app.insert,maps,self.app.get_ds(sig["dataset"]),fid)
                self.last_scene = fid,scene
            scene = self.last_scene[1]
            require(p2.mesh_lighting_supported(scene.frame),"Ánh sáng của khung này chưa được hỗ trợ.")
            poses = []
            rain_provenance = {} if weather["model"]=="rain" else None
            cloud,ids,lidar = scene.points,np.zeros(len(scene.points),np.uint8),[]
            cloud,ids,lidar = weather_scan(self.app,scene,poses,cloud,ids,lidar,weather,sig["seed"],rain_provenance)

            def scan(layout):
                return weather_scan(self.app,scene,layout,*raycast_scene(scene,self.assets,layout),
                                    weather,sig["seed"],rain_provenance)

            requested = 0 if delete else sig["k"]
            saved = self.frames.get(fid)
            if not hasattr(scene,"mesh_lane_hypotheses"):
                scene.mesh_lane_hypotheses = list(lane_pose_hypotheses(scene,self.config.label))
                if saved:
                    saved_rows = saved["physical_grid"]["valid_poses"]
                    saved_keys = {(p["x"],p["y"],p["yaw"]) for p in saved_rows}
                    scene.mesh_lane_hypotheses = saved_rows + [
                        p for p in scene.mesh_lane_hypotheses
                        if (p["x"],p["y"],p["yaw"]) not in saved_keys]
            rows = scene.mesh_lane_hypotheses
            saved_count = len(saved["physical_grid"]["valid_poses"]) if saved else 0
            rejects = {}
            rng = np.random.default_rng(sig["seed"])
            prior = q.get("p2_mesh_from",[""])[0]
            action = q.get("p2_mesh_action",[""])[0]
            available = {name:asset for name,asset in self.assets.items()
                         if (not strict or name not in self.review_assets)
                         and (name!=PEDESTRIAN_GROUP or selected_asset==name)
                         and (not selected_asset or name==selected_asset)}
            if selected_asset:
                require(selected_asset in available,"Asset unavailable: "+selected_asset+" "+
                        ", ".join(self.bank.get(selected_asset,{}).get("reasons") or ["REVIEW_ONLY_OR_UNKNOWN"]))
            elif requested:
                require(available, "NO_COMPATIBLE_GLTF_ASSET: "+self.config.label)
                if anchor:
                    require(self.config.anchor_asset in available, "ANCHOR_ASSET_UNAVAILABLE: "+self.config.anchor_asset)
            camera_inputs = {}
            rgb_attempts = 0
            validated_cameras = {}
            eligible_poses = None
            prefer_variety = not selected_asset and not prior and not anchor

            def paired(layout, cloud, ids):
                validated_cameras.clear()
                pending = {p["object_id"] for p in layout}
                failures = set()
                for channel in CAMERAS:
                    cam = scene.frame["cams"][channel]
                    if channel not in camera_inputs:
                        plate = p2.rgb(cam["path"])
                        evidence = load_evidence(BASE/"truck_completion/foreground",fid,channel,cam["path"])
                        camera_inputs[channel] = plate,evidence
                    plate,evidence = camera_inputs[channel]
                    if not any(p2.projection(p["box"],cam,plate.shape[1],plate.shape[0]) for p in layout):
                        continue
                    shaders = {n:camera_appearance(scene,self.assets[n],layout,cam,plate)
                               for n in {p["asset"] for p in layout}}
                    for shader in shaders.values():
                        shader.clip_foreground = partial(clip_with_depth,evidence=evidence)
                    output = render_camera(scene,self.assets,layout,cam,plate,cloud,ids,shaders)
                    _,_,mask,_,records = output
                    validated_cameras[channel] = output,next(iter(shaders.values())),evidence
                    pending.difference_update(np.unique(mask))
                    failures.update(channel+" "+r.get("reason",r["status"]) for r in records
                                    if r["status"]=="RENDER_FAILED")
                    require(set(np.unique(mask)) - {0} == {r["id"] for r in records if r["status"] in VISIBLE},
                            "MESH_INSTANCE_MASK_MISMATCH")
                    require(np.array_equal(np.isfinite(output[1]),mask>0),"Mesh mask/depth mismatch")
                if failures:
                    return "; ".join(sorted(failures))
                if not pending:
                    return None
                return "NO_VISIBLE_RGB_FOR_IDS_" + ",".join(map(str,sorted(pending)))
            edited = None
            if prior and not delete:
                previous_snapshot = self.get(prior)
                require(not previous_snapshot.get("diagnostic_mode"),"Rain diagnostic cannot be edited")
                source = previous_snapshot["info"]
                require(source["scene"]==fid,"Mesh edit must keep destination fixed")
                poses = list(source["poses"])
                require(action in ("add","move","rotate","delete"),"Invalid mesh edit")
                if action!="add":
                    object_id = int(q.get("p2_mesh_id",["0"])[0])
                    edited = next((p for p in poses if p["object_id"]==object_id),None)
                    require(edited is not None,"Mesh object ID not found")
                    poses.remove(edited)
                requested = len(poses)+int(action!="delete")
                require(requested<=self.config.max_instances,"Mesh review supports up to six trucks")
                cloud,ids,lidar = scan(poses)

            def place(index,name,object_id,yaw_delta=0.):
                nonlocal rgb_attempts
                asset = self.assets[name]
                saved = dict(rows[index], **dict(zip(("length","width","height"),asset.size)))
                saved["yaw"] += yaw_delta
                if yaw_delta and scene.lane_evidence(saved)["status"]!="verified":
                    reason = "LANE_HEADING_UNVERIFIED"
                else:
                    valid,why = revalidate(scene,{"physical_grid":{"valid_poses":[saved]}},asset)
                    reason = next(iter(why),None)
                    if valid:
                        pose = dict(valid[0],index=index,asset=name,object_id=object_id,
                                    mesh_sha256=asset.sha256,yaw_delta=yaw_delta)
                        if any(core.bev_overlap(pose["box"],p["box"],scene.insert.GAP) for p in poses):
                            reason = "SYNTHETIC_FOOTPRINT_COLLISION"
                        else:
                            try:
                                result = scan(poses+[pose])
                            except ValueError as exc:
                                if str(exc) not in ("NO_RECORDED_RAY_HITS_VISIBLE_TRUCK","WEATHER_REMOVED_ALL_TRUCK_RETURNS"):
                                    raise
                                reason = str(exc)
                            else:
                                rgb_attempts += 1
                                reason = paired(poses+[pose],*result[:2])
                                if reason is None:
                                    poses.append(pose)
                                    return result
                validated_cameras.clear()
                rejects[reason] = rejects.get(reason,0)+1
                return None

            if requested and not prior and not anchor:
                # Preserve saved pose indices for editing, then search fresh
                # positions with each model's own footprint and contacts.
                order = rng.permutation(len(rows)-saved_count)+saved_count
                cache_key = (fid,sig["seed"],tuple(available))
                cached = getattr(scene,"mesh_pool_cache",None)
                if cached is not None and cached[0]==cache_key:
                    pool,reject_counts = cached[1:]
                else:
                    pool,reject_counts = [],{}
                    # A pose's check depends only on the scene, the model and the pose; the seed only picks which
                    # rows to try. Keep each result with the scene so a new seed re-checks only rows not seen yet.
                    checked = scene.__dict__.setdefault("mesh_revalidated",{})
                    for name,asset in available.items():
                        self.bridge.check_preview()
                        live = prioritize_road_poses(
                            scene.g,rows,asset,order,600 if saved_count else 1800,ground_model=scene.model)
                        indices = [int(i) for i in np.r_[np.arange(saved_count),live]]
                        for i in indices:
                            if (name,i) not in checked:
                                valid,why = revalidate(scene,{"physical_grid":{"valid_poses":[rows[i]]}},asset)
                                checked[name,i] = (valid[0],None) if valid else (None,next(iter(why)))
                            pose,reason = checked[name,i]
                            if pose is None:
                                reject_counts[reason] = reject_counts.get(reason,0)+1
                            else:
                                pool.append(dict(pose,index=i,asset=name,mesh_sha256=asset.sha256,yaw_delta=0.))
                    scene.mesh_pool_cache = (cache_key,pool,reject_counts)
                rejects.update(reject_counts)
                counts = Counter(p["asset"] for p in pool)
                eligible_poses = {name:counts[name] for name in available}
                signature = {key:value for key,value in sig.items() if key!="k"}
                camera_policy = "strict" if strict else "review"
                previous = next((snap for snap in reversed(self.snapshots.values())
                                 if snap["selected_asset"]==selected_asset
                                 and snap["info"]["camera_policy"]==camera_policy
                                 and {key:value for key,value in snap["signature"].items() if key!="k"}==signature),
                                None)
                retained = []
                if previous and previous["signature"]["k"]>requested:
                    original = previous["info"]["poses"]
                    if len(original)>=requested:
                        retained = [[dict(p,box=dict(p["box"])) for p in original[:requested]]]
                layouts = best_layouts(pool,requested,sig["seed"],core.bev_overlap,scene.insert.GAP,
                                       budget=12 if prefer_variety else 8,prefer_variety=prefer_variety)
                for layout in chain(retained,layouts):
                    self.bridge.check_preview()
                    try:
                        result = scan(layout)
                    except ValueError as exc:
                        if str(exc) not in ("NO_RECORDED_RAY_HITS_VISIBLE_TRUCK","WEATHER_REMOVED_ALL_TRUCK_RETURNS"):
                            raise
                        reason = str(exc)
                    else:
                        rgb_attempts += 1
                        reason = paired(layout,*result[:2])
                        if reason is None:
                            poses = layout
                            cloud,ids,lidar = result
                            break
                    rejects[reason] = rejects.get(reason,0)+1
            elif requested>len(poses):
                if anchor:
                    require(0<=int(anchor)<len(rows),"Saved pose index invalid")
                # Live lane grids contain unfiltered samples; saved grids already
                # passed a physical prefilter. Keep the expensive RGB budget separate.
                geometry_budget = 60 if saved else 1800
                indices = [int(anchor)] if anchor else list(rng.permutation(len(rows))[:geometry_budget])
                if action=="rotate":
                    require(edited is not None,"Missing rotation object")
                    indices = [edited["index"]]
                if action=="move":
                    indices = [i for i in indices if i!=edited["index"]]
                names = list(available)
                if edited:
                    names = [edited["asset"]]
                elif anchor:
                    names = [selected_asset or self.config.anchor_asset]
                else:
                    rng.shuffle(names)
                for index in indices:
                    self.bridge.check_preview()
                    if len(poses)>=requested or rgb_attempts>=18:
                        break
                    used = {p["asset"] for p in poses}
                    order = sorted(names,key=lambda name:name in used)
                    object_id = edited["object_id"] if edited else next(i for i in range(1,256)
                                if all(p["object_id"]!=i for p in poses))
                    yaw_delta = (float(q.get("p2_mesh_yaw_deg",["0"])[0])*np.pi/180+edited["yaw_delta"]
                                 if action=="rotate" else 0.)
                    require(np.isfinite(yaw_delta),"Invalid yaw")
                    for name in order:
                        if rgb_attempts>=18:
                            break
                        result = place(int(index),name,object_id,yaw_delta)
                        if result is not None:
                            cloud,ids,lidar = result
                            break
            if prior and action=="delete" and poses:
                require(paired(poses,cloud,ids) is None,"Mesh deletion exposes unresolved camera evidence")
            require(not prior or action=="delete" or len(poses)==requested,
                    "Mesh edit rejected: "+str(rejects))
            sensors = calibration(scene.frame) if weather["model"]=="rain" else None
            rain = rain_field(sensors[0],fid,scene.frame.get("group"),weather,sig["seed"]) if sensors else None
            if q.get("p2_controlled_rain",["0"])[0]=="1":
                require(rain is not None and not poses and delete,"Controlled rain requires a diagnostic mesh snapshot")
                with Image.open(scene.frame["cams"]["CAM_FRONT"]["path"]) as image:
                    rain = controlled_field(rain,sensors,scene.points,*image.size)
                # Use the recorded beam directions and surfaces in this fixture.
                cloud,ids = scene.points.copy(),np.zeros(len(scene.points),np.uint8)
                rain_provenance[id(cloud)] = (scene.points,np.arange(len(cloud)))
            rain_lidar_audit = {}
            ray_input = rain_provenance[id(cloud)] if rain is not None else None
            before_returns = cloud.copy() if rain is not None else None
            rain_hits = physical_rain_returns(rain,cloud,ids,rain_lidar_audit,reference=ray_input) if rain is not None else {}
            boxes,dropped = self.app.recount(cloud,scene.frame["boxes"])
            from synthetic_assets import annotate_pose
            pose_calibration = (sensors or calibration(scene.frame)) if poses else None
            for pose,stats in zip(poses,lidar):
                pose["box"].update(label=self.config.label,synthetic=True,n_pts=stats["accepted_returns"],mesh=True)
                annotate_pose(pose,self.config.label,sig["dataset"],fid,scene.frame.get("group"),
                              pose_calibration[0]["world"] if pose_calibration else None)
                if pose["asset"]=="Fuel_Truck":
                    pose["component_annotations"] = fuel_component_annotations(self.fuel_bounds,pose)
                    pose["box"]["label"] = "tractor + trailer (review)"
                elif pose["asset"]=="Fire_Truck":
                    pose["box"]["label"] = "fire apparatus (review)"
                elif pose["asset"]==PEDESTRIAN_GROUP:
                    pose["box"]["label"] = "adult + child (group review)"
                boxes.append(pose["box"])

            def compute(*args,**kwargs):
                return scene.points,scene.g,cloud,boxes,dropped,{},[],weather if weather["model"]!="none" else None

            self.bridge.local.mesh_compute = compute
            try:
                view = self.app.play(q)
            finally:
                self.bridge.local.mesh_compute = None
            token = PREFIX+secrets.token_hex(16)
            info = dict(token=token,scene=fid,poses=poses,pose=poses[0] if poses else None,weather=weather,
                        requested_objects=requested,
                        placement_source="saved_and_live_lane_grid" if saved_count else "live_lane_grid",
                        candidate_count=len(rows),camera_policy="strict" if strict else "review",asset_bank=self.bank,
                        asset_counts={n:sum(p["asset"]==n for p in poses) for n in self.bank},rgb_attempts=rgb_attempts,seed=sig["seed"],lidar=lidar,cloud_sha256=array_hash(cloud),
                        eligible_poses_by_asset=eligible_poses,prefer_variety=prefer_variety,
                        placement_rejections=rejects, lidar_seconds=time.perf_counter()-started)
            if poses:
                info["mesh_sha256"] = poses[0]["mesh_sha256"]
            self.snapshots[token] = dict(info=info,scene=scene,cloud=cloud,ids=ids,report=None,
                                         boxes=clean(boxes),signature=sig,selected_asset=selected_asset,
                                         sensors=sensors,rain=rain,rain_hits=rain_hits,rain_lidar_audit=rain_lidar_audit,
                                         rain_ray_input=ray_input,rain_before_returns=before_returns,
                                         validated_cameras=validated_cameras if poses else {})
            self.prune_snapshots()
            for row,pose in zip((r for r in view["boxes"] if r["syn"]),poses):
                row.update(object_id=pose["object_id"],asset=pose["asset"])
            view.update(p1p2_token=token,p1p2_ver=RENDER_VERSION,mesh_review=clean(info))
            return view

    def play_with_scene_search(self,q):
        """Only switch frames on explicit opt-in, keeping the scene and QC fixed."""
        sig = self.bridge.signature(q)
        frames = self.app.get_ds(sig["dataset"])["frames"]
        start = sig["scene"]
        require(start in frames,"Khung đích không hợp lệ.")
        group = frames[start].get("group")
        peers = sorted((fid for fid,f in frames.items() if group and f.get("group")==group
                        and p2.mesh_lighting_supported(f)),key=lambda fid:frames[fid]["bin"])
        best = self.play(q)
        if best["mesh_review"]["poses"] and len(best["mesh_review"]["poses"])==sig["k"]:
            return best
        if not peers:
            return best
        # Sample different parts of the scene. Nearby frames often share the
        # same slope or foreground and do not help a short bounded search.
        last = len(peers)-1
        candidates = dict.fromkeys([start,peers[0],peers[-1],peers[last//2],
                                    peers[last//4],peers[3*last//4]])
        attempted = []
        for fid in candidates:
            if fid!=start:
                view = self.play(dict(q,scene=[fid]))
                if len(view["mesh_review"]["poses"])>len(best["mesh_review"]["poses"]):
                    best = view
            else:
                view = best
            attempted.append(dict(frame=fid,accepted=len(view["mesh_review"]["poses"])))
            if len(best["mesh_review"]["poses"])==sig["k"]:
                break
        return dict(best,p1p2_scene=best["mesh_review"]["scene"],p2_scene_search=attempted,
                    p2_scene_changed=best["mesh_review"]["scene"]!=start)

    def has_snapshot(self,token):
        return token in self.snapshots or token in self.rain_diagnostics

    def get(self,token):
        require(self.has_snapshot(token),"Mesh review snapshot expired.")
        return self.rain_diagnostics[token] if token in self.rain_diagnostics else self.snapshots[token]

    def rain_diagnostic(self, source_token, mode, rate):
        require(mode in ("controlled","current"),"Invalid rain diagnostic mode")
        with self.lock:
            source = self.get(source_token)
            require(not source.get("diagnostic_mode") and not (source["rain"] or {}).get("controlled"),
                    "Select a working scene snapshot")
            if mode=="current" and source["rain"] is not None:
                return dict(token=source_token,mode=mode,source_token=source_token)
            scene,info = source["scene"],source["info"]
            sensors = calibration(scene.frame)
            require(sensors is not None and all(sensors[1].get(c) for c in CAMERAS),
                    "Rain diagnostic requires calibrated nuScenes sensors")
            # Match the established controlled fixture and keep its parameters
            # independent of the active scene's weather controls.
            rate = 75 if mode=="controlled" else float(rate or 75)
            require(5<=rate<=150,"Invalid diagnostic rain rate")
            weather = dict(model="rain",rate=rate,wet=0.,spray=0.)
            key = (source_token,mode,rate)
            for token,snap in self.rain_diagnostics.items():
                if snap["diagnostic_key"]==key:
                    self.rain_diagnostics.move_to_end(token)
                    return dict(token=token,mode=mode,source_token=source_token)

            field = rain_field(sensors[0],info["scene"],scene.frame.get("group"),weather,info["seed"])
            if mode=="controlled":
                with Image.open(scene.frame["cams"]["CAM_FRONT"]["path"]) as image:
                    field = controlled_field(field,sensors,scene.points,*image.size)
                before = scene.points
                ids = np.zeros(len(before),np.uint8)
                poses,stats,counts = [],[],{}
                boxes,_ = self.app.recount(before,scene.frame["boxes"])
            else:
                before,ids = source["cloud"],source["ids"]
                poses,stats,counts = info["poses"],info["lidar"],info["asset_counts"]
                boxes = source["boxes"]
            provenance = (before,np.arange(len(before)))
            cloud = before.copy()
            lidar_audit = {}
            hits = physical_rain_returns(field,cloud,ids,lidar_audit,reference=provenance)
            require(np.array_equal(cloud[ids!=0],before[ids!=0]),"Rain diagnostic changed protected object points")
            token = PREFIX+secrets.token_hex(16)
            diagnostic_info = dict(info,token=token,weather=weather,poses=poses,
                                   pose=poses[0] if poses else None,asset_counts=counts,lidar=stats,
                                   requested_objects=len(poses),cloud_sha256=array_hash(cloud),
                                   diagnostic_mode=mode,source_token=source_token)
            if not poses:
                diagnostic_info.pop("mesh_sha256",None)
            snap = dict(info=diagnostic_info,scene=scene,cloud=cloud,ids=ids,boxes=boxes,
                        report=None,sensors=sensors,rain=field,rain_hits=hits,rain_lidar_audit=lidar_audit,
                        rain_ray_input=provenance,rain_before_returns=before,validated_cameras={},
                        diagnostic_mode=mode,source_token=source_token,diagnostic_key=key)
            self.rain_diagnostics[token] = snap
            while len(self.rain_diagnostics)>4:
                self.rain_diagnostics.popitem(last=False)
            return dict(token=token,mode=mode,source_token=source_token)

    def report_rain_on_current(self, token, snap):
        # Reuse the exact production composite, visible instance mask and mesh
        # depth. Only the diagnostic rain pass writes into the new token folder.
        parent = snap["source_token"]
        report = self.report(parent)
        info,scene = snap["info"],snap["scene"]
        cameras = {}
        for channel in CAMERAS:
            source,target = self.root/parent/channel,self.root/token/channel
            target.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(source/"mask.png",target/"mask.png")
            depth = None
            if (source/"depth.npz").is_file():
                shutil.copyfile(source/"depth.npz",target/"depth.npz")
                with np.load(target/"depth.npz",allow_pickle=False) as z:
                    depth = z["visible_depth_m"]
            cam = scene.frame["cams"][channel]
            proof = {}
            sensor = snap["sensors"][1][channel]
            image = weather_rgb(p2.rgb(source/"after.png"),cam,scene.points,depth,
                                info["weather"],info["seed"]+CAMERAS.index(channel),
                                rain=snap["rain"],camera_sensor=sensor,proof=proof)
            proof["binding"] = np.array([token,snap["rain"]["field_id"],channel,str(sensor["timestamp"])])
            np.savez_compressed(target/"rain.npz",**proof)
            Image.fromarray(image).save(target/"after.png")
            rows = [r for r in report["records"] if r["camera"]==channel]
            Image.fromarray(p2.cuboid_overlay(image,rows,cam,include_failed=True,allow_clipped=True)).save(target/"overlay.png")
            cameras[channel] = dict(report["cameras"][channel],rgb_sha256=p2.sha(target/"after.png"))

        result = clean(dict(report,**info) | dict(cameras=cameras,visual_qc="DIAGNOSTIC",
                       training_ready=False,export_review_allowed=False,
                       export_block_reason="Rain diagnostic is isolated from CVAT export"))
        write(self.root/token/"report.json",result)
        snap["report"] = result
        return result

    def report(self,token,*,channel=None):
        with self.lock:
            snap = self.get(token)
            if snap["report"] is not None:
                return snap["report"]
            if snap.get("diagnostic_mode")=="current":
                return self.report_rain_on_current(token,snap)
            single_camera = channel is not None and snap.get("diagnostic_mode")=="controlled"
            if single_camera:
                per_channel = snap.setdefault("diagnostic_camera_reports",{})
                if channel in per_channel:
                    return per_channel[channel]
            channels = (channel,) if single_camera else CAMERAS
            scene,info = snap["scene"],snap["info"]
            poses = info["poses"]
            records,cameras,counts,errors = [],{},{},[]
            folder = self.root/token
            folder.mkdir(exist_ok=True)
            for channel in channels:
                if not single_camera and channel in snap.get("diagnostic_camera_reports",{}):
                    cached = snap["diagnostic_camera_reports"][channel]
                    cameras.update(cached["cameras"])
                    counts.update(cached["per_camera"])
                    records.extend(cached["records"])
                    errors.extend(cached["errors"])
                    continue
                cam = scene.frame["cams"][channel]
                start = time.perf_counter()
                plate = p2.rgb(cam["path"])
                fast,mask = plate,np.zeros(plate.shape[:2],np.uint8)
                counter = counts[channel] = dict(visible=0,partial=0,fully_occluded=0,out_of_view=0,failed=0)
                target = folder/channel
                target.mkdir(exist_ok=True)
                rows = []
                depth = None
                if poses:
                    validated = snap["validated_cameras"].get(channel)
                    if validated is None:
                        names = {p["asset"] for p in poses}
                        assets = snap.get("manual_assets") or self.assets   # manual_mesh.studio renders here, on demand
                        appearance = {n:camera_appearance(scene,assets[n],poses,cam,plate) for n in names}
                        evidence = load_evidence(BASE/"truck_completion/foreground",info["scene"],channel,cam["path"])
                        for shader in appearance.values():
                            shader.clip_foreground = partial(clip_with_depth,evidence=evidence)
                        output = render_camera(scene,assets,poses,cam,plate,snap["cloud"],snap["ids"],appearance)
                        shader = next(iter(appearance.values()))
                    else:
                        output,shader,evidence = validated
                    fast,depth,mask,raw,rows = output
                    fast = shader.finish_camera(scene,poses,cam,plate,fast,mask)
                    if evidence is not None:
                        protect = (evidence[0]|evidence[1])&(mask==0)
                        fast[protect] = plate[protect]
                    require(np.array_equal(np.isfinite(depth),mask>0),"Mesh mask/depth mismatch")
                    if mask.any():
                        save_npz(target/"depth.npz",visible_depth_m=depth,
                                 **{f"object_{i}":d for i,d in raw.items()})
                changed_pixels = np.any(fast != plate, axis=2) if rows else None
                for row in rows:
                    status = row["status"]
                    visible = status in VISIBLE
                    if visible:
                        row["rgb_changed_pixels"] = int(np.count_nonzero((mask == row["id"]) & changed_pixels))
                        require(row["rgb_changed_pixels"] > 0, "RENDERED_MASK_WITHOUT_RGB_CONTRIBUTION")
                    bucket,view_status = {
                        "VISIBLE_RENDERED":("visible","NO_OCCLUSION_DETECTED"),
                        "VISIBLE_WITH_UNCERTAIN_FOREGROUND":("visible","UNCERTAIN_FOREGROUND"),
                        "PARTIALLY_OCCLUDED":("partial","PARTIALLY_OCCLUDED_ESTIMATED"),
                        "FULLY_OCCLUDED":("fully_occluded","FULLY_OCCLUDED_ESTIMATED"),
                        "OUT_OF_VIEW":("out_of_view","OUT_OF_VIEW"),
                        "RENDER_FAILED":("failed","NOT_RENDERED"),
                    }[status]
                    counter[bucket] += 1
                    row.update(camera=channel, object_id=row["id"],index=row["id"], visibility_status=view_status,
                               occluded=bucket in ("partial","fully_occluded"),
                               occlusion_fraction=(row.get("real_occluded_pixels",0)+row.get("synthetic_occluded_pixels",0))
                               /max(1,row.get("rendered_silhouette_pixels",0)),
                               truncated=bool(row.get("touches_image_edge") or row.get("near_plane_clipped_triangles")),
                               status="RENDERED_REVIEW_ONLY" if visible else view_status)
                    row["class"] = row["box"]["label"]
                    row["asset"] = next(p["asset"] for p in poses if p["object_id"]==row["id"])
                    records.append(row)
                    if bucket=="failed":
                        errors.append(channel+" "+row["reason"])
                rain_proof = {}
                fast = weather_rgb(
                    fast,cam,scene.points,depth,info["weather"],info["seed"]+CAMERAS.index(channel),
                    ground=scene.g,boxes=scene.frame["boxes"]+[p["box"] for p in poses],
                    vehicles=self.app.weather.VEHICLES,rain=snap["rain"],
                    camera_sensor=snap["sensors"][1].get(channel) if snap["sensors"] else None,
                    proof=rain_proof)
                if rain_proof:
                    rain_proof["binding"] = np.array([token,snap["rain"]["field_id"],channel,
                                                       str(snap["sensors"][1][channel]["timestamp"])])
                    save_npz(target/"rain.npz",**rain_proof)
                overlay = p2.cuboid_overlay(fast,rows,cam,include_failed=True,allow_clipped=True)
                Image.fromarray(fast).save(target/"after.png",compress_level=1)
                Image.fromarray(overlay).save(target/"overlay.png",compress_level=1)
                Image.fromarray(mask).save(target/"mask.png",compress_level=1)
                cameras[channel] = dict(changed=bool(mask.any()), after="after", overlay="overlay",
                                        seconds=time.perf_counter()-start, mask_sha256=array_hash(mask),
                                        rgb_sha256=p2.sha(target/"after.png"))
            visible_ids = {r["object_id"] for r in records if r["status"]=="RENDERED_REVIEW_ONLY"}
            export_reason = None
            if snap.get("diagnostic_mode") or (snap["rain"] or {}).get("controlled"):
                export_reason = "Rain diagnostic is isolated from CVAT export"
            elif snap.get("manual_mesh"):
                export_reason = "Bố cục GLB này chỉ dùng để kiểm chứng. Xuất CVAT đang khóa."
            elif not poses:
                export_reason = "Không có xe đồng bộ để xuất."
            elif any(p["asset"]==PEDESTRIAN_GROUP for p in poses):
                export_reason = "Mẫu mẹ và bé dùng một mesh và một ID nhóm; chưa có nhãn riêng cho từng người."
            elif any(p["box"]["label"] != self.config.label for p in poses):
                export_reason = "Bố cục có xe tổ hợp với nhãn thành phần chưa được hỗ trợ trong xuất CVAT."
            elif errors or visible_ids != {p["object_id"] for p in poses}:
                export_reason = "Ảnh RGB chưa đồng bộ đủ với các xe đã chèn."
            report = dict(info,review_only=True,synthetic_count=len(poses),fixed_preview=True,
                          records=records,cameras=cameras,per_camera=counts,errors=errors,
                          rendered_unique_objects=len(visible_ids),
                          fully_occluded_object_camera_pairs=sum(c["fully_occluded"] for c in counts.values()),
                          training_ready=False,export_review_allowed=export_reason is None,
                          export_block_reason=export_reason,visual_qc="PENDING",
                          committed_by_class=dict(Counter(p["box"]["label"] for p in poses)))
            if single_camera:
                per_channel[channel] = clean(report)
                return per_channel[channel]
            write(folder/"report.json",report)
            snap["validated_cameras"].clear()
            snap["report"] = clean(report)
            return snap["report"]

    def proof(self, token, channel, *, include_rain=True):
        require(channel in CAMERAS,"Invalid camera")
        with self.lock:
            report = self.report(token)
            snap = self.get(token)
            sensors = snap["sensors"] or calibration(snap["scene"].frame)
            return clean(proof_rows(self.root/token/channel, channel, snap, report, sensors, include_rain=include_rain))

    def rain_proof(self, token, channel, control):
        require(channel in CAMERAS,"Invalid camera")
        require(control in ("","correct","intrinsics","extrinsics","timestamp","depth","id","lidar_xyz","replay"),"Invalid diagnostic")
        with self.lock:
            self.report(token,channel=channel)
            snap = self.get(token)
            folder = self.root/token/channel
            if not snap["rain"] or not (folder/"rain.npz").is_file():
                return {"status":"NOT_VERIFIED","reason":"NO_TIMESTAMPED_RAIN","rows":[]}
            if control=="replay":
                return clean(rain_replay(folder,channel,snap))
            return clean(audit_camera(folder,channel,snap,control or "correct"))

    def rain_export(self, token):
        with self.lock:
            self.report(token)
            snap = self.get(token)
            require(snap["rain"] is not None,"No timestamped rain field")
            return export_snapshot(self.root/token,snap)

    def rain_buffer_image(self, token, channel, kind):
        from io import BytesIO
        require(channel in CAMERAS and kind in ("ids","depth","rain"),"Invalid rain buffer image")
        with self.lock:
            self.report(token,channel=channel)
            target = self.root/token/channel/"rain.npz"
            require(target.is_file(),"No timestamped rain buffer")
            with np.load(target,allow_pickle=False) as data:
                ids = data["ids"]
                if kind=="ids":
                    pixels = np.stack([(ids*k)%251 for k in (37,71,131)],axis=-1).astype(np.uint8)
                elif kind=="depth":
                    pixels = np.where(np.isfinite(data["depth"]),255-np.clip(data["depth"]*10,0,254),0).astype(np.uint8)
                else:
                    pixels = data["streak_intensity"]
            stream = BytesIO()
            Image.fromarray(pixels).save(stream,format="PNG")
            return stream.getvalue()

    def visual_review(self, token, decision):
        require(decision in ("approve","reject"),"Invalid visual review decision")
        with self.lock:
            report = self.get(token)["report"]
            require(report is not None,"Chưa có ảnh xem trước để duyệt.")
            if decision == "approve":
                require(report["export_review_allowed"] and report["visual_qc"]!="REJECTED",
                        report["export_block_reason"] or "Lượt chèn đã bị loại.")
            report["visual_qc"] = "APPROVED_FOR_REVIEW" if decision=="approve" else "REJECTED"
            write(self.root/token/"report.json",report)
            return {"visual_qc":report["visual_qc"]}

    def export(self, body, cookie):
        kind,token = body.get("kind"),body.get("p1p2_token")
        require(kind in ("cvat","cvat_push"),"Invalid export kind")
        with self.bridge.export_lock,self.lock:
            snap = self.get(token)
            require(not snap.get("diagnostic_mode") and not snap.get("manual_mesh")
                    and not (snap["rain"] or {}).get("controlled"), "Review snapshot is isolated from CVAT export")
            report = snap["report"]
            require(self.bridge.signature({**body,"p2_policy":"mesh_review"})==snap["signature"]
                    and body.get("p2_mesh_asset","")==snap["selected_asset"],
                    "Thiết lập đã thay đổi. Hãy dựng và duyệt lại cảnh.")
            require(report and report["export_review_allowed"],
                    report and report["export_block_reason"] or "Chưa có ảnh RGB đủ điều kiện xuất.")
            require(report["visual_qc"]=="APPROVED_FOR_REVIEW","Hãy duyệt ảnh trên sáu camera trước khi xuất.")
            scene,cloud,owners = snap["scene"],snap["cloud"],snap["ids"]
            poses = snap["info"]["poses"]
            ids = {p["object_id"] for p in poses}
            require(set(np.unique(owners))-{0}==ids and array_hash(cloud)==report["cloud_sha256"],
                    "LiDAR đã thay đổi sau khi duyệt.")
            boxes = [dict(b) for b in snap["boxes"]]
            first_mesh = len(boxes)-len(poses)
            for box,pose in zip(boxes[first_mesh:],poses):
                require(box==clean(pose["box"]),"Cuboid mesh đã thay đổi sau khi duyệt.")
                box["occluded"] = object_occlusion([r for r in report["records"] if r["object_id"]==pose["object_id"]])
            cams,visible_ids = {},set()
            for name in CAMERAS:
                folder = self.root/token/name
                path = folder/"after.png"
                require(p2.sha(path)==report["cameras"][name]["rgb_sha256"],"Ảnh RGB đã thay đổi: "+name)
                with Image.open(folder/"mask.png") as image:
                    mask = np.asarray(image)
                expected = {r["object_id"] for r in report["records"]
                            if r["camera"]==name and r["status"]=="RENDERED_REVIEW_ONLY"}
                require(array_hash(mask)==report["cameras"][name]["mask_sha256"]
                        and set(np.unique(mask))-{0}==expected,"Mask RGB không khớp: "+name)
                visible_ids.update(expected)
                cams[name] = {**scene.frame["cams"][name],"path":str(path)}
            require(visible_ids==ids,"Có xe trong LiDAR thiếu RGB.")
            app = self.app
            auth = app.cvat_auth(cookie) if kind=="cvat_push" else None
            fid = report["scene"]
            key = "p1p2_"+token
            output = self.bridge.export_root/token
            output.mkdir(exist_ok=True)
            files = ("task.zip","annotations.zip","review.json")
            with app.COMPUTE,tempfile.TemporaryDirectory(dir=output) as directory:
                stage = Path(directory)
                app.MEM[key] = cloud
                try:
                    meta = {k:scene.frame[k] for k in ("group","ts") if k in scene.frame}
                    dataset = {"name":"Truck Mesh Review","frames":{fid:{**meta,"bin":"mem:"+key,"boxes":boxes}}}
                    count,annotations = write_cvat(app.tools.cvat,dataset,stage,images={fid:cams})
                    require(count==1 and annotations==len(boxes),"Số cuboid trong gói CVAT không khớp.")
                    with zipfile.ZipFile(stage/"task.zip") as package:
                        pcd = [name for name in package.namelist() if name.endswith(".pcd")]
                        require(len(pcd)==1 and package.read(pcd[0])==app.tools.pcd_bytes(cloud),"Gói có LiDAR sai.")
                        for name,cam in cams.items():
                            images = [path for path in package.namelist() if path.startswith("related_images/") and path.endswith("_"+name+".png")]
                            require(len(images)==1 and package.read(images[0])==Path(cam["path"]).read_bytes(),"Gói có RGB sai: "+name)
                            calibration = json.loads(package.read(images[0]+".json"))["meta"]["sensorsData"]
                            require(calibration["intrinsicMatrix"]==np.asarray(cam["K"]).ravel().tolist()
                                    and calibration["extrinsicMatrix"]==np.c_[cam["R"],cam["t"]].ravel().tolist(),
                                    "Gói có hiệu chuẩn sai: "+name)
                    with zipfile.ZipFile(stage/"annotations.zip") as package:
                        document = json.loads(package.read("annotations/default.json"))
                        labels = document["categories"]["label"]["labels"]
                        rows = document["items"][0]["annotations"]
                        require(len(rows)==len(boxes),"Số annotation CVAT không khớp.")
                        for index,(annotation,box) in enumerate(zip(rows,boxes)):
                            require(annotation["id"]==index and labels[annotation["label_id"]]["name"]==box["label"]
                                    and annotation["position"]==[round(box[k],3) for k in "xyz"]
                                    and annotation["scale"]==[round(box[k],3) for k in ("length","width","height")]
                                    and annotation["rotation"]==__import__("cvatio").rotation(box)
                                    and annotation["attributes"]["origin"]==("synthetic" if box.get("synthetic") else "real"),
                                    "Cuboid CVAT không khớp snapshot.")
                    write(stage/"review.json",dict(report,export_backend="fast",cvat_annotation_ids={
                        p["object_id"]:first_mesh+i for i,p in enumerate(poses)}))
                    for name in files:
                        (stage/name).replace(output/name)
                finally:
                    app.MEM.pop(key,None)
            result = dict(message=f"CVAT REVIEW ONLY · {len(poses)} xe đồng bộ, 6 ảnh camera.",
                          files=list(files),file_base="/api/p1p2/file/"+token)
            if auth is not None:
                tid = app.cvat_upload(auth,"Truck Mesh REVIEW ONLY | "+fid,sorted({b["label"] for b in boxes}),output)
                result.update(url=f"{app.CVAT}/tasks/{tid}",message=result["message"]+f" CVAT task #{tid}.")
            return result

    def cycles(self,token,channel):
        require(channel in CAMERAS,"Invalid camera")
        with self.cycles_lock:
            with self.lock:
                snap = self.get(token)
                report = self.report(token)
            if p2.nighttime(snap["scene"].frame):
                return {"status":"SKIPPED","reason":"RGB ban đêm dùng chế độ Xem nhanh."}
            if report["weather"]["model"] in ("fog","rain"):
                return {"status":"SKIPPED","reason":"Mưa và sương dùng ảnh Fast Preview mô phỏng."}
            if not report["cameras"][channel]["changed"]:
                counts = report["per_camera"][channel]
                return {"status":"SKIPPED","reason":next((k for k,v in counts.items() if v),"NO_INSERTED_OBJECT")}
            cam = snap["scene"].frame["cams"][channel]
            folder = self.root/token/channel
            job = folder/"cycles"
            if (job/"cycles_overlay.png").is_file() and (job/"metrics.json").is_file():
                return {"status":"READY","cached":True,**read(job/"metrics.json")}
            plate,fast,mask = (p2.rgb(cam["path"]),p2.rgb(folder/"after.png"),
                               np.asarray(Image.open(folder/"mask.png")))
            rows = [r for r in report["records"] if r["camera"]==channel]
            resolved = {r["object_id"] for r in rows if r["status"] in
                        ("RENDERED_REVIEW_ONLY","FULLY_OCCLUDED_ESTIMATED")}
            selected = [(self.assets[p["asset"]],p) for p in snap["info"]["poses"] if p["object_id"] in resolved]
            with np.load(folder/"depth.npz") as data:
                order = sorted(resolved)
                planes = np.stack([data[f"object_{i}"] for i in order])
                raw = planes.min(0)
                nearest = np.asarray(order)[planes.argmin(0)]
                safe = (mask>0)&(mask==nearest)
                if not safe.any():
                    return {"status":"SKIPPED","reason":"CYCLES_OWNERSHIP_UNVERIFIED"}
                depth = np.where(safe,data["visible_depth_m"],np.inf)
                rgb,metrics = render_color(self.blender,*selected[0],cam,
                                           snap["cloud"][np.isin(snap["ids"],order),:3],plate,fast,safe,
                                           depth,raw,job,self.textures,objects=selected)
            metrics.update(object_ids=order,fast_fallback_pixels=int(((mask>0)&~safe).sum()))
            write(job/"metrics.json",metrics)
            Image.fromarray(p2.cuboid_overlay(rgb,rows,cam,allow_clipped=True)).save(job/"cycles_overlay.png")
            return {"status":"READY","cached":False,**metrics}

    def image(self,token,channel,kind,backend):
        require(channel in CAMERAS and kind in ("original","after","overlay","mask"),"Invalid camera request")
        with self.lock:
            snap = self.get(token)
            if kind=="original":
                return Path(snap["scene"].frame["cams"][channel]["path"]).read_bytes(),"image/jpeg"
            self.report(token,channel=channel)
            folder = self.root/token/channel
            if backend=="cycles" and kind in ("after","overlay"):
                path = folder/"cycles"/("cycles_composite.png" if kind=="after" else "cycles_overlay.png")
                require(path.is_file(),"Cycles preview unavailable")
            else:
                path = folder/(kind+".png")
            return path.read_bytes(),"image/png"
