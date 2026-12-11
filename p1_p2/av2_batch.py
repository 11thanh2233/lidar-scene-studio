"""Persist AV2 reviews in Studio's existing batch and Results views."""
from collections import Counter
import hashlib
import json
from threading import Thread
import time
import zipfile

import numpy as np


def start(service, body):
    app = service.app
    if app.JOB["id"]:
        raise ValueError("Đang có một lô chạy")
    if body.get("traps"):
        raise ValueError("AV2_TRAPS_REQUIRE_RGB_AND_LIDAR_RECOMPOSITION")
    mode = body.get("mode","p1")
    if mode not in ("p1","b0"):
        raise ValueError("Invalid AV2 batch mode")
    count = int(app.num(body,"k",3,1,10))
    seed = int(app.num(body,"seed",42,0,1_000_000))
    total = int(app.num(body,"targets",3,1,12))
    manual = body.get("manual") or {}
    compiled = None
    if body.get("spec"):
        from av2_workflows import compile_preset
        compiled = compile_preset(service,body["spec"])
        if not compiled["manual"] or compiled["report"]["short"]:
            raise ValueError("AV2_SPEC_INCOMPLETE: "+json.dumps(compiled["report"],ensure_ascii=False))
        manual=compiled["manual"]
    frames = list(manual or body.get("frames") or [])
    if not frames:
        population = list(service.index["frames"])
        frames = np.random.default_rng(seed).choice(population,size=total,replace=False).tolist()
    if len(frames)>12 or len(set(frames))!=len(frames) or set(frames)-service.index["frames"].keys():
        raise ValueError("Invalid AV2 batch frames (12 max)")
    options = compiled["weather"] if compiled else app.weather_args(body)
    labels = body.get("labels") or []
    if isinstance(labels,str):
        labels = [labels]
    rid = time.strftime("%m%d-%H%M%S")+"-"+mode
    folder = app.RUNS/rid
    folder.mkdir()
    meta = dict(id=rid,name=str(body.get("name") or rid)[:60],dataset=service.index["name"],
                status="running",created=time.strftime("%Y-%m-%d %H:%M"),has_map=True,
                params=dict(mode=mode,k=count,seed=seed,weather=options,manual=manual,labels=labels,
                            targets=len(frames),balance=False,traps=False))
    if compiled:
        meta.update(spec=body["spec"],spec_report=compiled["report"])
    app.write_meta(meta)
    app.JOB.update(id=rid,stage="AV2 · chèn và kiểm tra camera",done=0,total=len(frames))
    Thread(target=generate,args=(service,meta,folder,frames),daemon=True).start()
    return meta


def generate(service, meta, folder, frames):
    from PIL import Image
    from mesh_cvat_annotations import object_occlusion

    app = service.app
    started = time.perf_counter()
    params = meta["params"]
    saved, audited, checks, status = {}, {}, [], {}
    rejected = Counter()
    try:
        for index,fid in enumerate(frames):
            options = params["weather"]
            q = {k:[str(v)] for k,v in dict(options,weather=options["model"],scene=fid,
                 mode="manual" if params["manual"] else params["mode"],k=params["k"],seed=params["seed"]+index,
                 picks=json.dumps((params["manual"] or {}).get(fid,[]))).items()}
            q["labels"] = params["labels"]
            with service.lock:
                response = service.play(q)
                token = response["p1p2_token"]
                report = service.report(token)
                snap = service.snapshots[token]
                augmented = folder/(f"after_{index:03d}.bin")
                snap["after"].tofile(augmented)
                original = service.index["frames"][fid]
                boxes = [dict(b) for b in original["boxes"]]
                for pose in report["poses"]:
                    camera_rows = [r for r in report["records"] if r["id"]==pose["object_id"]]
                    observed = any(r.get("visible_pixels",0) for r in camera_rows)
                    failed = any(r["status"]=="RENDER_FAILED" for r in camera_rows)
                    codes = "E_AV2_RENDER_FAILED" if failed else "" if observed else "E_AV2_NO_RGB"
                    checks.append(dict(scene=fid,idx=len(boxes),label=pose["synthetic_category"],codes=codes))
                    boxes.append(dict(pose["box"],occluded=object_occlusion(camera_rows),
                                      object_id=pose["object_id"],track=pose.get("track_uid"),
                                      asset_sha256=pose["asset_sha256"]))
                saved[fid] = dict(original,bin=augmented.name,dim=snap["after"].shape[1],
                                  parent_bin=original["bin"],parent_dim=snap["cloud"].shape[1],boxes=boxes,cams={})
                payload={}
                for channel, entry in report["cameras"].items():
                    if entry.get("unavailable"):
                        continue
                    camera,_,image,rain,render = service.camera_buffers(token,channel)
                    path = folder/(f"rgb_{index:03d}_{channel}.png")
                    Image.fromarray(image).save(path)
                    orig=folder/(f"original_{index:03d}_{channel}.jpg")
                    orig.write_bytes(camera["path"].read_bytes())
                    arrays=folder/(f"buffers_{index:03d}_{channel}.npz")
                    np.savez_compressed(arrays,mask=render["ids"],depth=render.get("depth",np.empty(0)),
                                        **({"rain_ids":rain["ids"],"rain_depth":rain["depth"]} if rain is not None else {}))
                    annotations=[]
                    for pose in report["poses"]:
                        yy,xx=np.where(render["ids"]==pose["object_id"])
                        if len(xx):
                            annotations.append(dict(object_id=pose["object_id"],category=pose["synthetic_category"],
                                                    xyxy=[int(xx.min()),int(yy.min()),int(xx.max())+1,int(yy.max())+1]))
                    payload[channel]=dict(original=orig.name,after=path.name,buffers=arrays.name,boxes_2d=annotations)
                    saved[fid]["cams"][channel] = {k:v for k,v in camera.items() if k in ("K","R","t","width","height")}
                    saved[fid]["cams"][channel]["path"] = path.name
                provenance=folder/(f"lidar_{index:03d}_provenance.npz")
                np.savez_compressed(provenance,owners=snap["ids"],original=snap["cloud"])
                audited[fid] = dict(report,payload=payload,cloud=augmented.name,provenance=provenance.name)
                status[fid] = {"inserted":bool(report["synthetic_count"]),
                               "valid_official":bool(report["synthetic_count"]),
                               "valid_extended":report["export_review_allowed"]}
                rejected.update(response["stats"]["rejects"])
                app.JOB["done"] += 1
        data = {"name":meta["dataset"],"adapter":"av2","forward":"x","frames":saved}
        (folder/"dataset.json").write_text(json.dumps(service.serialize(data),ensure_ascii=True),encoding="utf-8")
        (folder/"av2_camera_audit.json").write_text(json.dumps(service.serialize(audited),ensure_ascii=True),encoding="utf-8")
        evidence = [folder/name for report in audited.values()
                    for name in (report["cloud"],report["provenance"],*(c[k] for c in report["payload"].values()
                               for k in ("original","after","buffers")))]
        evidence.extend((folder/"dataset.json",folder/"av2_camera_audit.json"))
        checksums = {path.name:hashlib.sha256(path.read_bytes()).hexdigest() for path in evidence}
        (folder/"av2_manifest.json").write_text(json.dumps(dict(training_export_allowed=False,
            dataset=meta["dataset"],params=params,frames=list(saved),sha256=checksums),ensure_ascii=False),encoding="utf-8")
        for dest in ("checks.csv","review_checks.csv"):
            app.validate.write_rows(checks,folder/dest)
        elapsed = time.perf_counter()-started
        summary = app.validate.summarize(checks,status)
        summary["valid_official_txt"] = "Vượt kiểm tra hình học AV2"
        summary["valid_extended_txt"] = "Vượt kiểm tra RGB đa camera AV2"
        meta.update(status="done",final="dataset.json",review="dataset.json",summary=summary,
                    insert=dict(scenes_per_hour_machine=round(len(frames)*3600/max(elapsed,1e-9),1),
                                rejects=dict(rejected)),seconds=round(elapsed,1),
                    training_export_allowed=False)
    except Exception as exc:
        meta.update(status="error",error=f"{type(exc).__name__}: {exc}")
    finally:
        try:
            app.write_meta(meta)
        finally:
            app.JOB.update(id=None,stage="",done=0,total=0)


def export_review(app,rid):
    from mesh_cvat_annotations import write_cvat

    meta=app.read_meta(rid)
    folder=app.run_dir(rid)
    if meta["status"]!="done" or not (folder/"av2_manifest.json").is_file():
        raise ValueError("AV2_BATCH_HAS_NO_VERIFIED_MANIFEST")
    audit=json.loads((folder/"av2_camera_audit.json").read_text(encoding="utf-8"))
    manifest=json.loads((folder/"av2_manifest.json").read_text(encoding="utf-8"))
    if not audit or any(not row["export_review_allowed"] or row["synthetic_count"]!=row["requested_count"]
                        for row in audit.values()):
        raise ValueError("AV2_BATCH_HAS_INCOMPLETE_OR_UNVERIFIED_FRAME")
    reviews=app.review_rows(folder)
    for fid in audit:
        votes={row["verdict"] for row in reviews if row["scene"]==fid}
        if votes!={"hop_le"}:
            raise ValueError("AV2_BATCH_REQUIRES_APPROVAL_FOR_EVERY_FRAME")
    for name,expected in manifest["sha256"].items():
        if hashlib.sha256((folder/name).read_bytes()).hexdigest()!=expected:
            raise ValueError("AV2_BATCH_ARTIFACT_HASH_MISMATCH")
    ds=app.load_ds(folder/meta["final"])
    portable,images,track_ids={}, {}, {}
    for i,(fid,fr) in enumerate(ds["frames"].items()):
        safe=f"av2_{i:03d}"
        portable[safe]={**fr,"boxes":[]}
        for box in fr["boxes"]:
            box=dict(box)
            if box.get("track") is not None:
                box["track"]=track_ids.setdefault(str(box["track"]),len(track_ids)+1)
            portable[safe]["boxes"].append(box)
        images[safe]={channel:{**cam,"path":str(folder/cam["path"])} for channel,cam in fr["cams"].items()}
    target=folder/"cvat"
    count,annotations=write_cvat(app.tools.cvat,{**ds,"frames":portable},target,images=images)
    if count!=len(audit) or annotations!=sum(len(frame["boxes"]) for frame in portable.values()):
        raise ValueError("AV2_BATCH_CVAT_ANNOTATION_COUNT_MISMATCH")
    with zipfile.ZipFile(target/"av2_review.zip","w",zipfile.ZIP_DEFLATED) as package:
        for name in ("task.zip","annotations.zip"):
            package.write(target/name,name)
        for name in ("av2_manifest.json",*manifest["sha256"]):
            package.write(folder/name,name)
    return dict(message=f"AV2 CVAT REVIEW ONLY · {count} frame, {annotations} cuboid",
                files=["cvat/task.zip","cvat/annotations.zip","cvat/av2_review.zip"])
