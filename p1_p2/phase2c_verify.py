"""Verify saved Phase 2C outputs and build side-by-side real-vehicle crops."""
import argparse
from collections import Counter
import math
from pathlib import Path
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw

import p2_render as p2
from phase2a_diagnostic import Scene, read,write
from phase2b_asset import TruckAsset
from phase2b_raster import render
from phase2b_validate import raycast_scene
from phase2c_asset import Candidate, OUTPUT, ROOT
from phase2c_benchmark import asset_path
from phase2c_material import camera_appearance


def fmt_crop(image, box, size):
    patch = image.crop(tuple(box))
    patch.thumbnail(size,Image.Resampling.LANCZOS)
    return patch


def compare_local(folder, name, camera, registration, record):
    inserted = np.asarray(record["roi_xyxy"])
    w,h = Image.open(folder/name/"original.jpg").size
    reference = []
    for real in registration["boxes"]:
        if real["label"] not in ("car","truck","bus","trailer"):
            continue
        projection = p2.projection(real,camera,w,h)
        if projection is None:
            continue
        roi = np.asarray(projection["roi"])
        if p2.m.area(roi)<12000 or roi[0]<8 or roi[1]<8 or roi[2]>w-8 or roi[3]>h-8:
            continue
        separation = np.linalg.norm((roi[:2]+roi[2:]-inserted[:2]-inserted[2:])/2)
        if separation>920:
            continue
        reference.append((real["label"]!="truck", float(separation), real, roi))
    if not reference:
        return None
    _,distance, real, roi = min(reference,key=lambda candidate: candidate[:2])
    with Image.open(folder/name/"original.jpg") as image:
        crop_real = fmt_crop(image,roi,(424,248))
    with Image.open(folder/name/"composite.png") as image:
        crop_rendered = fmt_crop(image,inserted,(424,248))
    board = Image.new("RGB",(896,305),(20,27,36))
    label = ImageDraw.Draw(board)
    label.text((16,12),f"real {real['label']} - original nuScenes",fill=(235,245,252))
    label.text((460,12),"synthetic truck - same frame",fill=(235,245,252))
    board.paste(crop_real,(16,40))
    board.paste(crop_rendered,(460,40))
    destination = folder/name/"nearby_vehicle.jpg"
    board.save(destination,quality=94)
    return dict(path=destination.relative_to(OUTPUT).as_posix(), reference_annotation=real.get("ann"),
                reference_label=real["label"], real_roi_px=roi.tolist(), synthetic_roi_px=inserted.tolist(),
                separation_px=distance)


def verify(folder, original, registration, asset, scene, check_lidar):
    case = read(folder/"result.json")
    with np.load(folder/"lidar.npz",allow_pickle=False) as data:
        cloud = data["points"]
        identity = data["instance_id"]
    changed = identity>0
    assert np.array_equal(cloud[~changed],original[~changed]) and np.array_equal(cloud[:,4],original[:,4])
    assert (np.linalg.norm(cloud[changed,:3],axis=1)<np.linalg.norm(original[changed,:3],axis=1)).all()
    assert len(case["cameras"])==6
    poses = [dict(pose,transform=np.asarray(pose["transform"])) for pose in case["geometry"]]
    if asset is not None:
        assert asset.sha256==case["mesh_sha256"]
        source = str(asset.source if isinstance(asset,Candidate) else asset.path)
        case["asset_source"] = dict(name=asset.name if isinstance(asset,Candidate) else "Truck trắng · Phase 2B",
                                    source_path=source, sha256=asset.sha256)
        write(folder/"result.json",case)
        if check_lidar:
            verification_cloud, verification_ids, _ = raycast_scene(scene,asset,poses)
            assert np.array_equal(verification_cloud,cloud) and np.array_equal(verification_ids,identity)
    directions = {}
    reference = {}
    counts = Counter()
    isolated_count = 0
    for name,camera in case["cameras"].items():
        directory = folder/name
        assert len(camera["records"])==len(case["geometry"])
        with Image.open(directory/"instances.png") as image:
            owner = np.asarray(image)
        with np.load(directory/"depth.npz",allow_pickle=False) as data:
            z = data["visible_depth_m"]
            assert np.array_equal(owner>0,np.isfinite(z))
            target = p2.rgb(directory/"original.jpg") if asset is not None else None
            appearance = camera_appearance(scene,asset,poses,camera["calibration"],target) if isinstance(asset,Candidate) else None
            seen=set()
            for row in camera["records"]:
                index = row["id"]
                seen.add(index)
                assert row["box"]==case["geometry"][index-1]["box"]
                key = f"object_{index}_pre_occlusion_m"
                if asset is not None and key in data:
                    _, depth, details = render(asset,poses[index-1]["transform"],camera["calibration"],
                                               target,appearance=appearance,capture_rgba=True)
                    assert np.array_equal(depth,data[key]), (folder,name,index)
                    rgba = details["isolated_rgba"]
                    assert np.array_equal(rgba[:,:,3]>0, np.isfinite(depth))
                    Image.fromarray(rgba).save(directory/f"isolated_{index}.png")
                    isolated_count += 1
                occupied = owner==index
                if occupied.any():
                    assert np.array_equal(z[occupied],data[f"object_{index}_pre_occlusion_m"][occupied])
                    assert occupied.sum()==row["visible_pixels"]
                    directions[f"{name}:{index}"] = (((math.degrees(p2.m.view(row["box"],camera["calibration"]))+180)%360)-180)
                    if name not in reference:
                        local = compare_local(folder,name,camera["calibration"],registration,row)
                        if local:
                            reference[name] = local
                counts[row["status"]] += 1
                counts["real_occluded_pixels"] += row.get("real_occluded_pixels",0)
                counts["synthetic_occluded_pixels"] += row.get("synthetic_occluded_pixels",0)
                if row.get("synthetic_occluded_pixels") and row.get("real_occluded_pixels",0)==0:
                    unoccluded = data[f"object_{index}_pre_occlusion_m"]
                    hidden = np.isfinite(unoccluded)&~occupied
                    assert hidden.sum()==row["synthetic_occluded_pixels"] and (z[hidden]<unoccluded[hidden]).all()
            assert seen==set(range(1,len(case["geometry"])+1))
    return dict(case=folder.relative_to(OUTPUT).as_posix(), checks_passed=True, camera_statuses=counts,
                reimported_glb_exact_lidar=check_lidar, isolated_rasters_depth_exact=isolated_count,
                view_azimuth_relative_to_truck_deg=directions, local_references=reference)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project",type=Path,required=True)
    parser.add_argument("--candidates",type=Path,required=True)
    parser.add_argument("--missing",action="store_true")
    parser.add_argument("--white-glb",type=Path)
    args=parser.parse_args()
    sys.path.insert(0,str(args.project))
    import core
    import insert
    import maps

    cv2.setNumThreads(2)
    ds=core.load_ds(args.project/"data"/"nusc.json")
    frames={f"{r['scene']}_f{r['frame']}":r["fid"] for r in read(ROOT/"runs"/"phase2a"/"audit.json") if r["label"]=="truck"}
    targeted=OUTPUT/"real_foreground_search.json"
    trials={r["case"]:r["frame_id"] for r in read(targeted) if "case" in r} if targeted.exists() else {}
    evidence = read(OUTPUT/"verification.json") if args.missing else []
    current = None
    asset = None
    white = TruckAsset(args.white_glb,clearance_variant=True) if args.white_glb else None
    checked = set()
    scenes = {}
    for folder in sorted({r.parent for r in OUTPUT.rglob("result.json")}):
        key=folder.relative_to(OUTPUT).as_posix()
        existing = next((r for r in evidence if r["case"]==key),None)
        if existing and (not folder.name.endswith("_white_reference") or not white or existing["isolated_rasters_depth_exact"]):
            continue
        fid=trials.get(key) or frames.get(folder.name.rsplit("_",1)[0].replace("_white",""))
        if not fid:
            continue
        frame=ds["frames"][fid]
        model = folder.parent.name if folder.parent != OUTPUT else None
        if model!=current:
            asset = Candidate(asset_path(args.candidates,model)) if model else None
            current = model
        if fid not in scenes:
            scenes[fid] = Scene(core,insert,maps,ds,fid)
        evidence = [row for row in evidence if row["case"]!=key]
        evidence.append(verify(folder,core.read_pts(ds,frame),frame,asset if model else white,scenes[fid],
                               bool(model and model not in checked and not args.missing)))
        checked.add(model)
        write(OUTPUT/"verification.json",evidence)
        print(key,"verified",evidence[-1]["isolated_rasters_depth_exact"],flush=True)
    write(OUTPUT/"verification.json",evidence)
    print(len(evidence),"synchronized cases and original vehicle comparisons verified")


if __name__=="__main__":
    main()
