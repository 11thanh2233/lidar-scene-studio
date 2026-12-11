"""AV2 placement presets and timestamped trajectory planning."""
from collections import Counter
import hashlib
from itertools import islice
import json

import numpy as np

from av2_adapter import transform
from av2_placement import select_layout
from p2_classes import LANE_VEHICLES


def frame_inputs(service,fid):
    frame=service.index["frames"][fid]
    name,sweep=frame["group"],frame["native_ns"]
    return service.placement_scene(name,sweep), service.scan(name,sweep)[2]


def place_zone(service,body):
    scene,rays=frame_inputs(service,body["scene"])
    obj=body["object"]
    label=obj["label"]
    where=obj.get("where",{})
    zone=where.get("zone","anywhere")
    if (zone not in service.app.scenespec.ZONES or obj.get("heading","auto") not in ("auto","along","random")
            or "hidden_by" in where):
        raise ValueError("AV2_ZONE_OR_HEADING_NOT_SUPPORTED")
    if obj.get("pose") or obj.get("motion",{}).get("type","static")!="static":
        raise ValueError("AV2_PRESET_REQUIRES_STATIC_RIGID_POSE")
    near,far=map(float,where.get("range",(6,40)))
    if not 0<=near<far<=60:
        raise ValueError("AV2_INVALID_PRESET_RANGE")
    seed=int(service.app.num(body,"seed",42,0,1_000_000))
    rng=np.random.default_rng(seed)
    models={name:row for name,row in service.synthetic_assets.bank(explicit=bool(obj.get("asset"))).items()
            if row[0]==label and (not obj.get("asset") or obj["asset"]==name)}
    if not models:
        raise ValueError("NO_COMPATIBLE_AV2_ASSET")
    candidates=list(scene.hypotheses(label))
    rng.shuffle(candidates)
    picks=[]
    for row in candidates:
        x,y=row["x"],row["y"]
        xy=np.array([[x,y]])
        distance=np.hypot(x,y)
        if not near<=distance<=far:
            continue
        if where.get("side")=="left" and y<=0 or where.get("side")=="right" and y>=0:
            continue
        if zone=="road" and not scene.g.on_native_road(xy)[0]:
            continue
        if zone=="roadside" and not scene.g.near_native_road_edge(xy)[0]:
            continue
        if zone=="crossing" and not scene.g.on_crossing(xy)[0]:
            continue
        if zone in ("ego_lane","oncoming_lane"):
            directions=scene.headings(x,y)
            if x<=0 or (zone=="ego_lane" and abs(y)>2.0) or not any(
                    (np.cos(theta)>0)==(zone=="ego_lane") for theta in directions):
                continue
        picks.append(dict(row,id=len(picks)+1,label=label,asset=obj.get("asset","")))
    if obj.get("group"):
        raise ValueError("AV2_GROUP_SPACING_PRESET_NOT_IMPLEMENTED")
    for old in body.get("existing",[]):
        # Preserve prior manual requests. Exact combined collision validation
        # still happens in Preview when the user applies the returned picks.
        picks=[p for p in picks if np.hypot(p["x"]-old["x"],p["y"]-old["y"])>2]
    count=int(service.app.num(obj,"count",1,1,10))
    poses,_,_,_,rejects,_=select_layout(scene,rays,models,"manual",picks,"",count,seed)
    result=[dict(x=p["box"]["x"],y=p["box"]["y"],yaw=float(p["box"]["yaw"]),
                 label=label,asset=p["asset"]) for p in poses]
    return dict(picks=result,rejects=dict(rejects))


def trajectory(service,body):
    fid=body["scene"]
    info=service.index["frames"][fid]
    name,sweep=info["group"],info["native_ns"]
    log=service.dataset.log(name)
    if body.get("free") or body.get("pose"):
        raise ValueError("AV2_TRAJECTORY_REQUIRES_UPRIGHT_RIGID_MODEL")
    points=np.asarray([body["a"],body["b"]],dtype=float)
    if points.shape!=(2,2) or not np.isfinite(points).all() or np.abs(points).max()>60:
        raise ValueError("AV2_INVALID_TRAJECTORY_ENDPOINT")
    label=body["label"]
    available={name:row for name,row in service.synthetic_assets.bank(explicit=bool(body.get("asset"))).items()
               if row[0]==label and (not body.get("asset") or body["asset"]==name)}
    if not available:
        raise ValueError("NO_COMPATIBLE_AV2_ASSET")
    asset=next(iter(available))
    stamps=sorted(log.sweeps)
    count=int(service.app.num(body,"n",6,2,40))
    stamps=stamps[stamps.index(sweep):][:count]
    if len(stamps)<2:
        raise ValueError("AV2_TRAJECTORY_NEEDS_TWO_SWEEPS_IN_SAME_LOG")
    stamps=np.array(stamps,dtype=np.int64)
    start=log.pose(sweep)
    world=transform(np.c_[points,np.zeros(2)],start)
    span=int(stamps[-1]-stamps[0])
    fractions=(stamps-stamps[0])/span
    reserved=set(body.get("existing_ids",[]))
    ident=next((n for n in range(1,256) if n not in reserved),None)
    if ident is None:
        raise ValueError("AV2_NO_FREE_OBJECT_ID")
    uid=hashlib.sha256(json.dumps([fid,asset,points.tolist(),span,ident]).encode()).hexdigest()[:20]
    plan,failed={},[]
    for stamp,fraction in zip(stamps,fractions):
        current=f"{name}/{stamp}"
        inverse=np.linalg.inv(log.pose(stamp))
        local=transform(world[0]+fraction*(world[1]-world[0]),inverse)
        direction=(world[1]-world[0])@inverse[:3,:3].T
        yaw=float(np.arctan2(direction[1],direction[0])) if label in LANE_VEHICLES and np.linalg.norm(direction[:2])>.001 else None
        if max(abs(local[:2]))>60:
            failed.append(dict(frame=current,reason="OUTSIDE_VIEW"))
            continue
        plan[current]=dict(x=float(local[0]),y=float(local[1]),yaw=yaw,label=label,asset=asset,id=ident,track_uid=uid,
                           timestamp_ns=str(stamp))
    return dict(picks=plan,frames=len(stamps),outside=len(failed),seconds=span/1e9,failed=failed,
                speed=float(np.linalg.norm(world[1]-world[0])/(span/1e9)),track_uid=uid,
                status="PENDING_FRAME_QC")


def compile_preset(service,spec, limit=None):
    app=service.app
    ds=service.index
    issues=app.scenespec.validate_spec(spec,ds)
    if issues:
        raise ValueError(" ".join(issues))
    spec=app.scenespec.normalize(spec,ds)
    filters=spec.get("frames",{})
    if filters.get("length",1)!=1 or filters.get("where",{}).get("min_road_m2"):
        raise ValueError("AV2_PRESET_REQUIRES_ONE_FRAME_AND_NATIVE_ZONE_FILTERS")
    unavailable=app.scenespec.unusable(spec,ds)
    if unavailable:
        raise ValueError("AV2_NATIVE_FRAME_FIELDS_UNAVAILABLE: "+", ".join(unavailable))
    objects=spec.get("objects",[])
    if any(obj.get("motion",{}).get("type","static")!="static" or obj.get("free") or obj.get("group") for obj in objects):
        raise ValueError("AV2_PRESET_UNSUPPORTED_MOTION_OR_GROUP")
    count=int(filters.get("scenes",1))
    if count>12 and limit is None:
        raise ValueError("AV2_PRESET_CPU_LIMIT_12_SCENES")
    target=min(count,limit) if limit else count
    manual, totals, rejects={},Counter(),Counter()
    for (fid,) in islice(app.scenespec.candidates(spec,ds), max(4,4*target)):
        items=[]
        for obj in objects:
            minimum=obj.get("count",1)
            if isinstance(minimum,(list,tuple)):
                minimum=minimum[0]
            result=place_zone(service,dict(scene=fid,object={**obj,"count":minimum},existing=items,seed=spec.get("seed",42)))
            rejects.update(result["rejects"])
            if len(result["picks"])<minimum:
                break
            items.extend(result["picks"])
        else:
            manual[fid]=items
            totals.update(p["label"] for p in items)
            if len(manual)>=target:
                break
    report=dict(scenes_requested=target,scenes=len(manual),short=target-len(manual),frames=len(manual),
                per_scene={k:v/max(1,len(manual)) for k,v in totals.items()},rejects=dict(rejects),
                notes=["Đã kiểm tra hình học và tia LiDAR cho vị trí. QC RGB chạy khi tạo lô."])
    return dict(manual=manual,weather=app.scenespec.weather_of(spec),report=report)
