"""Exact-position, mixed-class Fast Preview placements."""
from collections import Counter
from copy import deepcopy
import io
import json
import math
import secrets
import zipfile

import numpy as np

from animal_donors import CONTACTS, SOURCES, animal_asset
from mesh_weather import RENDER_VERSION, weather_scan
from p1p2 import CAMERAS, array_hash, clean, require
from p2_classes import DEMO_MESH_CLASSES, EXTRA_MESH_CLASSES, MESH_LANE_VEHICLES, STATIC
from phase2a_diagnostic import Scene, lane_pose_hypotheses
from phase2b_validate import raycast_scene
from phase2c_benchmark import revalidate
from sensor_proof import calibration, physical_rain_returns, rain_field


def catalog(service, dataset=None):
    return clean(service.bridge.synthetic_assets.catalog)


def placements(app, dataset, raw):
    parsed = app.picks_arg(dataset, raw)
    explicit = [value["id"] for value in raw if "id" in value]
    require(all(type(i) is int and 1 <= i <= 255 for i in explicit)
            and len(set(explicit)) == len(explicit), "INVALID_OR_DUPLICATE_OBJECT_ID")
    free_ids = (i for i in range(1, 256) if i not in explicit)
    for pick, extras in zip(parsed, raw):
        name = extras.get("asset", "")
        require(isinstance(name, str) and len(name) <= 200, "INVALID_ASSET_NAME")
        pick.update(id=extras["id"] if "id" in extras else next(free_ids), asset=name)
        pick["unsupported_pose"] = any(extras.get(key, default) != default for key,default in
                                       (("pitch",0),("roll",0),("scale",1)))
    return parsed


def exact_pose(scene, pick, asset, index, loose=False):
    """loose=True is the second try of a hand-placed object: a heading set by hand is kept even against or
    across the lane, and the ground checks use the loose limits of GroundContact.lim. The box is marked loose."""
    label = pick["label"]
    x,y,yaw = pick["x"],pick["y"],pick["yaw"]
    if label in MESH_LANE_VEHICLES:
        headings = scene.lanes.headings(x,y)
        require(len(headings) > 0 or loose and yaw is not None, "LANE_HEADING_UNVERIFIED")
        if yaw is None:
            yaw = float(headings[0])
        elif not loose:
            require(min(abs(scene.lanes.difference(yaw, h)) for h in headings)
                    <= scene.lanes.MAX_DEVIATION + 1e-8, "WRONG_LANE_HEADING")
    elif yaw is None:
        yaw = 0.
    # Static objects and animal scenarios may use pedestrian-area ground
    # evidence. Keep the semantic label on the actual mesh cuboid.
    support_label = label
    if label not in MESH_LANE_VEHICLES and (label in SOURCES or label in STATIC or label in EXTRA_MESH_CLASSES):
        support_label = "pedestrian"
    source = dict(x=x,y=y,yaw=yaw,label=support_label)
    scene.model.loose = loose
    try:
        valid,reasons = revalidate(scene, {"physical_grid":{"valid_poses":[source]}}, asset)
    finally:
        scene.model.loose = False
    require(bool(valid), next(iter(reasons), "GROUND_VALIDATION_FAILED"))
    pose = valid[0]
    pose["box"].update(label=label, synthetic=True, mesh=True, pick=index, **({"loose": True} if loose else {}))
    pose.update(index=index, asset=asset.name, object_id=pick["id"], mesh_sha256=asset.sha256,
                source_glb=str(asset.source), pitch=pose["box"].get("pitch",0.),
                roll=pose["box"].get("roll",0.), scale=1., source_scale=asset.uniform_scale)
    return pose


def random_picks(scene, bank, seed, count, selected_class=""):
    rng = np.random.default_rng(seed)
    labels = [label for label, assets in bank.items()
              if (not selected_class or selected_class==label)
              and any(row["status"]=="SYNC_REVIEW_AVAILABLE" or
                      (label in SOURCES or (selected_class==label and label in DEMO_MESH_CLASSES))
                      and row["status"]=="REVIEW_ONLY" for row in assets.values())]
    pools = {}
    for kind in ("truck", "pedestrian"):
        points = list(lane_pose_hypotheses(scene, kind))
        pools[kind] = (points, iter(rng.permutation(len(points))[:600]))
    if not labels:
        return
    for index in range(min(240, 40 * count)):
        if index % len(labels) == 0:
            rng.shuffle(labels)
        label = labels[index % len(labels)]
        points, order = pools["truck" if label in MESH_LANE_VEHICLES else "pedestrian"]
        candidate = next(order, None)
        if candidate is not None:
            position = dict(points[candidate])
            if label in EXTRA_MESH_CLASSES and label not in MESH_LANE_VEHICLES:
                position["yaw"] = float(rng.uniform(-np.pi,np.pi))
            yield dict(position, label=label, asset="", id=index+1, unsupported_pose=False)


def play(service, q, *, random_mixed=False, weather_from=None):
    import core
    import maps
    import p2_render as p2

    app,bridge = service.app,service.bridge
    sig = bridge.signature(q)
    fid,dataset,weather,seed = (sig[k] for k in ("scene","dataset","weather","seed"))
    picks = [] if random_mixed else placements(app,dataset,json.loads(q.get("picks",["[]"])[0]))
    requested = sig["k"] if random_mixed else len(picks)
    bank = bridge.synthetic_assets.catalog
    selected_asset = q.get("p2_mesh_asset",[""])[0] if random_mixed else ""
    if selected_asset:
        bank = {label:{selected_asset: rows[selected_asset]} for label,rows in bank.items() if selected_asset in rows}
        require(len(bank)==1, "ASSET_NOT_REGISTERED_FOR_SYNTHETIC_CLASS")
        selected_label = next(iter(bank))
        row = bank[selected_label][selected_asset]
        require(row["status"] in ("SYNC_REVIEW_AVAILABLE","REVIEW_ONLY"),
                ", ".join(row.get("reasons",[])) or "ASSET_NOT_AVAILABLE_FOR_SYNTHETIC_CLASS")
        # Explicit review-only selection uses the same mesh, never a fallback.
        bank = {selected_label:{selected_asset:dict(row,status="SYNC_REVIEW_AVAILABLE")}}
    selected_class = sig["random_mesh_label"]
    rng = np.random.default_rng(seed)
    # The Studio asks twice for one hand placement: p2_stage=lidar answers with the point cloud alone (no camera render,
    # no snapshot), then the full request renders the six cameras and reuses the placements found here.
    lidar_only = q.get("p2_stage",[""])[0] == "lidar" and not random_mixed and not weather_from
    draft_key = json.dumps(sig,sort_keys=True)
    with service.lock, app.COMPUTE:
        bridge.check_preview()
        if getattr(service,"manual_scene", (None,None))[0] != (dataset,fid):
            service.manual_scene = (dataset,fid),Scene(core,app.insert,maps,app.get_ds(dataset),fid)
        scene = service.manual_scene[1]
        assets,poses,logs = {},[],[]
        if weather_from:
            source = service.get(weather_from)
            previous = source["signature"]
            require(not source.get("diagnostic_mode") and not (source["rain"] or {}).get("controlled"),
                    "WEATHER_SOURCE_IS_DIAGNOSTIC")
            require(all(previous.get(k) == sig.get(k) for k in ("dataset","scene","mode","seed","k","labels","random_mesh_label")),
                    "WEATHER_SOURCE_LAYOUT_CHANGED")
            require(previous["weather"] != weather, "WEATHER_SOURCE_UNCHANGED")
            poses = deepcopy(source["info"]["poses"])
            logs = deepcopy(source["info"].get("manual_picks", []))
            for log in logs:
                log["why"] = Counter(log["why"])
            requested = source["info"]["requested_objects"]
            random_mixed = source["info"].get("random_mixed",False)
            assets = source.get("manual_assets",service.assets)
        provenance = {} if weather["model"] == "rain" else None

        last = []   # layout scanned last and its answer: fill() ends on the very layout the loop below scans first

        def scan(layout):
            same = [id(p) for p in layout]
            if last and last[0] == same:
                return last[1]
            last.clear()   # a scan that fails must not leave the answer of an older layout behind
            last[:] = same,cast(layout)
            return last[1]

        def cast(layout):
            if layout:
                points, ids, counts = raycast_scene(scene, assets, layout)
            else:
                points, ids, counts = scene.points, np.zeros(len(scene.points),np.uint8), []
            if provenance is not None:
                provenance.clear()
            return weather_scan(app,scene,layout,points,ids,counts,weather,seed,provenance)

        proposals = iter(random_picks(scene,bank,seed,requested,selected_class) if random_mixed else picks)

        def fill():
            while len(poses) < requested:
                pick = next(proposals, None)
                if pick is None:
                    break
                index = len(logs)
                label,name = pick["label"],pick["asset"]
                candidates = bank.get(label,{})
                allow_review = not random_mixed or label in SOURCES or (
                    selected_class==label and label in DEMO_MESH_CLASSES)
                statuses = ("SYNC_REVIEW_AVAILABLE","REVIEW_ONLY") if allow_review else ("SYNC_REVIEW_AVAILABLE",)
                valid_names = [n for n,row in candidates.items() if row["status"] in statuses]
                if random_mixed:
                    rng.shuffle(valid_names)
                used = Counter(p["asset"] for p in poses)
                log = dict(placed=False, why=Counter(), tried=0, object_id=pick["id"])
                logs.append(log)
                if not label:
                    log["why"]["SELECT_SEMANTIC_CLASS_FOR_ALL_CLASSES"] += 1
                    continue
                if name and name not in valid_names:
                    log["why"].update(candidates.get(name,{}).get("reasons") or ["ASSET_NOT_REGISTERED_FOR_CLASS"])
                    continue
                if not valid_names:
                    log["why"].update(["NO_COMPATIBLE_GLTF_ASSET"])
                    for row in candidates.values():
                        log["why"].update(row.get("reasons",[]))
                    continue
                # "track" only links one object across frames (AI Prompter motion); this frame's pose is still x, y, yaw
                if pick["unsupported_pose"] or any(k in pick for k in ("free","pose","size")):
                    log["why"]["LEGACY_FREE_OR_NON_RIGID_POSE_UNSUPPORTED"] += 1
                    continue
                if not p2.mesh_lighting_supported(scene.frame):
                    log["why"]["UNSUPPORTED_SCENE_LIGHTING"] += 1
                    continue
                # Hand-placed objects get a second, loose round. Every asset is tried under the strict rules first,
                # so a pick that was placed before the loose round existed still gets the same asset and pose.
                for loose in ((False,) if random_mixed else (False,True)):
                    gap = scene.insert.LOOSE_GAP if loose else scene.insert.GAP
                    for candidate in ([name] if name else sorted(valid_names,key=lambda n:used[n])):
                        asset = bridge.synthetic_assets.asset(label, candidate)
                        assets[candidate] = asset
                        log["tried"] += 1
                        try:
                            pose = exact_pose(scene,pick,asset,index,loose)
                            require(not any(core.bev_overlap(pose["box"], p["box"], gap)
                                            for p in poses), "SYNTHETIC_FOOTPRINT_COLLISION")
                            scan(poses+[pose])
                        except ValueError as exc:
                            log["why"][str(exc).replace("VISIBLE_TRUCK","VISIBLE_OBJECT").replace("TRUCK_RETURNS","OBJECT_RETURNS")] += 1
                            continue
                        log.update(placed=True,asset=candidate)
                        poses.append(pose)
                        break
                    if log["placed"]:
                        break

        draft,service.manual_draft = getattr(service,"manual_draft",None),None
        if draft and draft[0] == draft_key and not lidar_only and not weather_from:
            poses,logs = deepcopy(draft[1]),deepcopy(draft[2])
            assets.update(draft[3])
        elif not weather_from:
            fill()
        if lidar_only:
            service.manual_draft = draft_key,deepcopy(poses),deepcopy(logs),dict(assets)
        # A valid pose can still lack observable RGB or encounter unresolved
        # foreground. Reject only at the requested coordinates and rerun the
        # remaining layout together so returned depth and ownership are current.
        camera_inputs = {}
        retries = 2 if random_mixed else 0
        while True:
            cloud,ids,lidar = scan(poses)
            validated = {}
            failures = {}
            visible = set()
            if poses and not lidar_only:
                for channel in CAMERAS:
                    result = service.render_layout_camera(scene,fid,channel,assets,poses,cloud,ids,camera_inputs)
                    validated[channel] = result
                    output = result[0]
                    visible.update(np.unique(output[2]))
                    for row in output[4]:
                        if row["status"]=="RENDER_FAILED":
                            failures.setdefault(row["id"],Counter())[channel+" "+row["reason"]] += 1
                for pose in poses:
                    i = pose["object_id"]
                    if i not in visible:
                        failures.setdefault(i,Counter())["NO_VISIBLE_RGB_IN_SIX_CAMERAS"] += 1
            if not failures:
                break
            require(not weather_from, "WEATHER_LAYOUT_RGB_UNRESOLVED: "+str(failures))
            for pose in poses:
                if pose["object_id"] in failures:
                    log = logs[pose["index"]]
                    log["placed"] = False
                    log["why"].update(failures[pose["object_id"]])
            poses = [p for p in poses if p["object_id"] not in failures]
            if retries:
                retries -= 1
                fill()

        sensors = calibration(scene.frame)
        rain = rain_field(sensors[0],fid,scene.frame.get("group"),weather,seed) if sensors and provenance is not None else None
        ray_input = provenance[id(cloud)] if rain is not None else None
        before_returns = cloud.copy() if rain is not None else None
        audit = {}
        hits = physical_rain_returns(rain,cloud,ids,audit,reference=ray_input) if rain is not None else {}
        boxes,dropped = app.recount(cloud,scene.frame["boxes"])
        for pose, stats in zip(poses,lidar):
            pose["box"]["n_pts"] = stats["accepted_returns"]
            asset = assets[pose["asset"]]
            pose.update(source_glb=str(asset.source), pitch=pose["box"].get("pitch",0.),
                        roll=pose["box"].get("roll",0.), scale=1., source_scale=asset.uniform_scale)
            from synthetic_assets import annotate_pose, mesh_sources
            annotate_pose(pose,pose["box"]["label"],dataset,fid,scene.frame.get("group"),
                          sensors[0]["world"] if sensors else None,**mesh_sources(asset))
            boxes.append(pose["box"])
        reasons = sum((p["why"] for p in logs if not p["placed"]), Counter())

        def compute(*args, **kwargs):
            return scene.points,scene.g,cloud,boxes,dropped,reasons,logs,weather if weather["model"]!="none" else None

        bridge.local.mesh_compute = compute
        try:
            view = app.play(q)
        finally:
            bridge.local.mesh_compute = None
        if lidar_only:
            for row,pose in zip((b for b in view["boxes"] if b["syn"]),poses):
                row.update(object_id=pose["object_id"],asset=pose["asset"],**({"loose":True} if pose["box"].get("loose") else {}))
            return dict(view,p1p2_draft=True)
        token = "mesh-review-"+secrets.token_hex(16)
        info = dict(token=token,scene=fid,poses=poses,weather=weather,seed=seed,
                    manual_mesh=True,random_mixed=random_mixed,requested_objects=requested,asset_counts=dict(Counter(p["asset"] for p in poses)),
                    lidar=lidar,cloud_sha256=array_hash(cloud),placement_rejections=dict(reasons),manual_picks=logs)
        service.snapshots[token] = dict(info=info,scene=scene,cloud=cloud,ids=ids,boxes=clean(boxes),report=None,
                                        sensors=sensors,rain=rain,rain_hits=hits,rain_lidar_audit=audit,
                                        rain_ray_input=ray_input,rain_before_returns=before_returns,
                                        validated_cameras=validated,manual_mesh=True,manual_assets=assets,signature=sig)
        service.prune_snapshots()
        for row,pose in zip((b for b in view["boxes"] if b["syn"]),poses):
            row.update(object_id=pose["object_id"],asset=pose["asset"],
                       **({"loose":True} if pose["box"].get("loose") else {}))
        return dict(view,p1p2_token=token,p1p2_ver=RENDER_VERSION)


SHAPE_SLACK = .15   # how far the model may be stretched away from its own proportions to fill the box


def fit_size(size, box):
    """Scale (x, y, z) that brings a model of this size to the box: uniform along the box's longest side, the other two
    sides within ±SHAPE_SLACK of that, so a model is never squashed out of shape. swap: the model's long side lies
    across (box length against model width), so it is turned a quarter. cost: how far the shapes still differ."""
    if size is None:
        return np.ones(3),False,9.
    best = None
    for swap in (False,True):
        b = np.asarray([box[1],box[0],box[2]] if swap else box,float)
        m = np.maximum(np.asarray(size,float),1e-3)
        i = int(np.argmax(b))
        k = b[i]/m[i]*np.clip(b/m/(b[i]/m[i]),1-SHAPE_SLACK,1+SHAPE_SLACK)
        cost = float(np.abs(np.log(b/m)).sum())
        if best is None or cost < best[2]:
            best = k,swap,cost
    return best


def scaled(asset, k):
    """Copy of a loaded GLB asset stretched by k = (x, y, z): vertices, contacts and size; normals and tangents follow."""
    from copy import copy
    out = copy(asset)
    def unit(v):
        return v/np.maximum(np.linalg.norm(v,axis=1,keepdims=True),1e-12)
    out.parts = []
    for part in asset.parts:
        p = {key:value for key,value in part.items() if key != "_ray_tree"}   # the ray tree belongs to the unscaled mesh
        p["v"],p["n"] = part["v"]*k,unit(part["n"]/k)
        p["tangent"] = part["tangent"].copy()
        p["tangent"][:,:3] = part["tangent"][:,:3]*k
        out.parts.append(p)
    out.size = np.asarray(asset.size)*k
    out.contacts = {n:(v*k,t*k) for n,(v,t) in asset.contacts.items()}
    out.used_vertices = asset.used_vertices*k
    return out


def studio(service, q):
    """Hand placements with the Studio's own LiDAR engine: the point cloud and the boxes are what a batch exports.
    P1–P2 only composites a GLB model at each placed box into the six photos (MeshReview.report renders them on demand)."""
    import core
    import maps
    import mesh
    import p2_render as p2
    from phase2b_raster import pose_matrix, transform_points

    app,bridge = service.app,service.bridge
    sig = bridge.signature(q)
    fid,dataset,weather,seed = (sig[k] for k in ("scene","dataset","weather","seed"))
    raw = json.loads(q.get("picks",["[]"])[0])
    with service.lock, app.COMPUTE:
        bridge.check_preview()
        view = app.play(q)
        cloud,boxes = app.play_memo(*app.play_args(q))[2:4]   # what app.play has just computed
        if getattr(service,"manual_scene", (None,None))[0] != (dataset,fid):
            service.manual_scene = (dataset,fid),Scene(core,app.insert,maps,app.get_ds(dataset),fid)
        scene = service.manual_scene[1]
        assets,poses = {},[]
        for box in boxes if p2.mesh_lighting_supported(scene.frame) else ():
            index = box.get("pick")
            # ponytail: an object tipped on its side or roof gets no model in the photos; rotate the GLB here when needed
            if not box.get("synthetic") or index is None or box.get("pose"):
                continue
            group = box["mesh"] if isinstance(box.get("mesh"),str) else box["label"]   # a 3D-model variant (zombie_dog) keeps its own GLB set
            catalog = bridge.synthetic_assets.catalog
            if group not in catalog:   # a merged class (pedestrian_child) borrows the GLB set of its 3D variant (baby_standing)
                group = next((m for m,c in mesh.CLASS.items() if c==group and m in catalog),group)
            rows = {n:row for n,row in catalog.get(group,{}).items()
                    if row["status"] in ("SYNC_REVIEW_AVAILABLE","REVIEW_ONLY")}
            want = [box[k] for k in ("length","width","height")]
            # Without a model chosen by hand, take the GLB whose size is closest to the box, then the least used one.
            used = [p["asset"].rsplit("@",1)[0] for p in poses]
            name = raw[index].get("asset") or (min(rows,key=lambda n:(fit_size(rows[n].get("dimensions_m"),want)[2],used.count(n)))
                                               if rows else None)
            if name not in rows:   # no model of this class: the object exists in the point cloud only
                continue
            asset = bridge.synthetic_assets.asset(group,name)
            # The camera shows the object at the size of the LiDAR box: the model is scaled to the box (and turned a
            # quarter when its long side lies across), standing on the base of the box.
            k,swap,_ = fit_size(asset.size,want)
            placed = dict(box,length=float(box["width" if swap else "length"]),width=float(box["length" if swap else "width"]),
                          yaw=float(box["yaw"])+(np.pi/2 if swap else 0.))
            key = f"{name}@{index}"
            asset = assets[key] = scaled(asset,k)
            placed["height"] = float(asset.size[2])
            placed["z"] = box["z"]-box["height"]/2+placed["height"]/2
            transform = pose_matrix(placed)
            # ponytail: the shadow falls on level ground at the base of the box; fit scene.model.surface for sloped roads
            poses.append(dict(index=index,object_id=len(poses)+1,asset=key,box=placed,transform=transform,scale=[round(float(v),3) for v in k],
                              ground=dict(plane_relative_center=[0.,0.,placed["z"]-placed["height"]/2]),
                              wheel_points_lidar_m={n:transform_points(p,transform) for n,(p,_) in asset.contacts.items()}))
            view["picks"][index]["asset"] = name
        if not poses:
            return view
        sensors = calibration(scene.frame)
        rain = rain_field(sensors[0],fid,scene.frame.get("group"),weather,seed) if sensors and weather["model"]=="rain" else None
        token = "mesh-review-"+secrets.token_hex(16)
        info = dict(token=token,scene=fid,poses=poses,weather=weather,seed=seed,manual_mesh=True,random_mixed=False,
                    lidar_engine="studio",requested_objects=len(raw),asset_counts=dict(Counter(p["asset"] for p in poses)),
                    lidar=[],cloud_sha256=array_hash(cloud),placement_rejections=view["stats"]["rejects"],manual_picks=view["picks"])
        # ids stay 0: the returns come from the Studio engine (a real donor or its own ray cast), not from this model,
        # so the "returns fall inside the silhouette" gate of render_camera does not apply.
        service.snapshots[token] = dict(info=info,scene=scene,cloud=cloud,ids=np.zeros(len(cloud),np.uint8),boxes=clean(boxes),
                                        report=None,sensors=sensors,rain=rain,rain_hits={},rain_lidar_audit={},
                                        rain_ray_input=None,rain_before_returns=None,validated_cameras={},
                                        manual_mesh=True,manual_assets=assets,signature=sig)
        service.prune_snapshots()
        return dict(view,p1p2_token=token,p1p2_ver=RENDER_VERSION)


def evidence(service,token):
    with service.lock:
        snap = service.get(token)
        require(snap.get("manual_mesh"), "MANUAL_MESH_SNAPSHOT_REQUIRED")
        report = service.report(token)
        path = service.root/token
        out = io.BytesIO()
        cloud = io.BytesIO()
        np.savez_compressed(cloud,cloud=snap["cloud"],object_ids=snap["ids"])
        def encode(data):
            return json.dumps(clean(data),ensure_ascii=False,indent=2)
        with zipfile.ZipFile(out,"w",compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("lidar.npz",cloud.getvalue())
            archive.writestr("report.json",encode(report))
            archive.writestr("calibration.json",encode(snap["sensors"]))
            for channel in CAMERAS:
                archive.write(snap["scene"].frame["cams"][channel]["path"], channel+"/original.jpg")
                for file in (path/channel).iterdir():
                    archive.write(file,channel+"/"+file.name)
        return out.getvalue()
