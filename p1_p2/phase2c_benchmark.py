"""Offline Phase 2C asset inspection, synchronized nuScenes benchmark and comparison."""
import argparse
from collections import Counter
import math
from pathlib import Path
import sys
import time

import cv2
import numpy as np
from PIL import Image, ImageDraw
from scipy.spatial import cKDTree

import p2_render as p2
from phase2a_diagnostic import Scene, read, write
from phase2b_asset import TruckAsset
from phase2b_raster import pose_matrix, render, transform_points
from phase2b_validate import disjoint, run_case, select_poses
from phase2c_asset import ASSETS, Candidate, OUTPUT, ROOT
from phase2c_material import PBR, camera_appearance


def camera_at(eye, target, focal):
    forward = target-eye
    forward /= np.linalg.norm(forward)
    up = [0, 0, 1] if abs(forward[2])<.97 else [1, 0, 0]
    right = np.cross(forward, up)
    right /= np.linalg.norm(right)
    r = np.stack([right, np.cross(forward,right), forward])
    return dict(R=r, t=-r@eye, K=[[focal,0,195],[0,focal,128],[0,0,1]])


def render_diagnostic(asset, folder):
    start = time.perf_counter()
    lod = asset.diagnostic_lod()
    scale = max(1., 4/float(np.linalg.norm(asset.size)))
    target = np.array([0.,0.,float(asset.size[2])*scale*.48])
    distance = float(np.linalg.norm(asset.size))*scale*1.48
    transform = np.diag([scale,scale,scale,1.])
    directions = {"Front": (1,0,.13), "Rear": (-1,0,.13), "Left": (.24,1,.17),
                  "Right": (.19,-1,.17), "Top": (.04,0,1), "Underbody": (.04,0,-1)}
    panel = Image.new("RGB",(1170,512),(226,230,233))
    for i,(name, direction) in enumerate(directions.items()):
        d = np.array(direction)
        camera = camera_at(target+d*distance/np.linalg.norm(d),target,380)
        gray = np.full((256,390,3),[225,229,232],np.uint8)
        rgb,depth,_ = render(asset,transform,camera,gray,appearance=PBR(asset,camera))
        assert np.isfinite(depth).any(), (asset.name,name)
        tile = Image.fromarray(rgb)
        draw = ImageDraw.Draw(tile)
        for pin,_ in asset.contacts.values():
            q = p2.m.camera_xyz(pin[None]*scale,camera)
            if q[0,2]>1:
                x,y = p2.m.uv(q,camera)[0]
                draw.ellipse((x-3,y-3,x+3,y+3), outline=(255,101,35),width=2)
        draw.text((12,12),name,fill=(35,48,61))
        panel.paste(tile,((i%3)*390,(i//3)*256))
    panel.save(folder/"diagnostic.jpg",quality=92)
    return dict(preview_triangles=lod or (asset.triangles-asset.degenerate), preview_lod_only=lod is not None,
                display_scale_only=scale,
                seconds=round(time.perf_counter()-start,3))


def revalidate(scene, source, asset):
    # Vertices >= 0.10 m above the lowest geometry must clear the plane after
    # solving the common tyre shift. Contact and all lower surfaces are checked
    # separately against the same +/-4 cm tolerance as the wheel checks.
    positions, rejected = [], Counter()
    lim = scene.model.lim   # strict limits unless manual placement is retrying this pose (GroundContact.loose)
    size = dict(zip(("length","width","height"),asset.size))
    v = asset.used_vertices
    tread = np.vstack([p[1] for p in asset.contacts.values()])
    vehicle = v[v[:,2]>=.10]
    contacts = [dict(xy_local_m=p[:2], z_relative_to_box_m=p[2]-asset.size[2]/2)
                for p,_ in asset.contacts.values()]
    for i,saved in enumerate(source["physical_grid"]["valid_poses"]):
        box = dict(saved, **size)
        center = [box["x"],box["y"]]
        z = scene.g.z(*center)
        box["z"] = z+asset.size[2]/2
        if not (scene.g.on_road(box) and scene.model.exact_road(box)):
            rejected["OFF_DRIVABLE_FOOTPRINT"] += 1
            continue
        if scene.collisions(box):
            rejected["EGO_OR_ANNOTATION_COLLISION"] += 1
            continue
        try:
            _, ground = scene.model.plan(box,{"gz":z},scene.insert.MAX_DZ,contacts)
        except ValueError as exc:
            rejected[str(exc)] += 1
            continue
        if ground.get("tilt"):
            box["pitch"],box["roll"] = ground["tilt"]
            footprint = scene.core.footprint_box(box)
            if not (scene.g.on_road(footprint) and scene.model.exact_road(footprint)):
                rejected["TILTED_FOOTPRINT_OUTSIDE_SURFACE"] += 1
                continue
            if scene.collisions(footprint):
                rejected["TILTED_FOOTPRINT_COLLISION"] += 1
                continue
        box["z"] += ground["dz_total_m"]
        if scene.occupied(box)>scene.insert.FREE_K:
            rejected["LIDAR_OCCUPIED_VOLUME"] += 1
            continue
        tf = pose_matrix(box)
        ground_plane, hits, _ = scene.model.surface(box)
        tread_world = transform_points(tread,tf)
        distance = cKDTree(hits).query(tread_world[:,:2])[0].max()
        if distance>lim(2.5, 4.):
            rejected["TREAD_UNSUPPORTED"] += 1
            continue
        def plane_gap(points):
            return points[:,2]-(points[:,:2]-center)@ground_plane[:2]-ground_plane[2]
        tyre_gap = plane_gap(tread_world)
        if np.abs(tyre_gap).max()>lim(.04, .08):
            rejected["TREAD_OUTSIDE_4_CM"] += 1
            continue
        clearance = plane_gap(transform_points(vehicle,tf)).min()
        if clearance<lim(0, -.04) or plane_gap(transform_points(v[v[:,2]<.10],tf)).min()<lim(-.04, -.08):
            rejected["MESH_PENETRATES_ROAD"] += 1
            continue
        positions.append(dict(index=i, box=box, transform=tf, ground=ground, tread_gaps_m=[tyre_gap.min(),tyre_gap.max()],
                              max_tread_support_distance_m=distance, clearance_m=clearance,
                              wheel_points_lidar_m={n:transform_points(p,tf) for n,(p,_) in asset.contacts.items()}))
    assert sum(rejected.values())+len(positions)==len(source["physical_grid"]["valid_poses"])
    return positions, rejected


def save_camera_review(folder, case):
    for name, data in case["cameras"].items():
        target = folder/name
        rows = []
        for row in data["records"]:
            if row["status"]=="OUT_OF_VIEW" or "roi_xyxy" not in row:
                continue
            rows.append(dict(row, index=row["id"], **{"class":"truck"}, occluded=row["status"] in
                        ("PARTIALLY_OCCLUDED","FULLY_OCCLUDED"), occlusion_fraction=1-row.get("visibility_fraction",1),
                        status="NOT_RENDERED" if row["status"]=="RENDER_FAILED" else "RENDERED_REVIEW_ONLY"))
        if rows:
            rgb = p2.rgb(target/"composite.png")
            view = p2.cuboid_overlay(rgb, rows, data["calibration"], include_failed=True)
            Image.fromarray(view).save(target/"cuboids.png")
        with np.load(target/"depth.npz", allow_pickle=False) as depths:
            z = depths["visible_depth_m"]
        finite = np.isfinite(z)
        if finite.any():
            h = np.zeros(z.shape,np.uint8)
            low,high = np.percentile(z[finite],[1,99])
            h[finite] = np.round(255*(1-np.clip((z[finite]-low)/max(high-low,.1),0,1))).astype(np.uint8)
            heat = cv2.applyColorMap(h,cv2.COLORMAP_TURBO)
            heat[~finite] = 0
            Image.fromarray(heat[:,:,::-1]).save(target/"depth_preview.png")


def load_scenes(ds, baseline, core, insert, maps):
    for row in read(baseline):
        if row["label"]!="truck" or not row["physical_grid"]["valid_poses"]:
            continue
        scene = Scene(core,insert,maps,ds,row["fid"])
        sizes = {}
        for channel, cam in scene.frame["cams"].items():
            with Image.open(cam["path"]) as image:
                sizes[channel] = image.size
        yield row, scene, sizes


def asset_path(root, name):
    files = sorted((root/name).glob("*.glb"))
    if len(files)!=1:
        raise ValueError(f"{name}: expected one GLB; found {len(files)}")
    return files[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--candidates", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, default=ROOT/"runs"/"phase2a"/"audit.json")
    parser.add_argument("--names", nargs="+", choices=tuple(ASSETS))
    parser.add_argument("--audit-only", action="store_true")
    parser.add_argument("--multi", action="store_true")
    parser.add_argument("--box-baseline", type=Path)
    args = parser.parse_args()
    sys.path.insert(0,str(args.project))
    import core
    import insert
    import maps

    cv2.setNumThreads(2)
    manifest_path = OUTPUT/"asset_manifest.json"
    OUTPUT.mkdir(parents=True,exist_ok=True)
    manifest = read(manifest_path) if manifest_path.exists() else {}
    ds = core.load_ds(args.project/"data"/"nusc.json")
    scenes = list(load_scenes(ds,args.baseline,core,insert,maps)) if not args.audit_only else []
    for name in args.names or ASSETS:
        folder = OUTPUT/name
        folder.mkdir(exist_ok=True)
        asset = Candidate(asset_path(args.candidates,name))
        row = asset.as_record()
        print(name, row["dimensions_native_m"], len(row["contacts"]), row["reasons"], flush=True)
        if args.audit_only:
            row["diagnostic"] = render_diagnostic(asset,folder)
            manifest[name] = row
            write(manifest_path,manifest)
            continue
        row["diagnostic"] = manifest.get(name,{}).get("diagnostic")
        row.update(benchmarks=[], placement={}, status="BLOCKED" if asset.rejected else "REVIEW")
        previous = manifest.get(name,{})
        if args.multi:
            row["benchmarks"] = [case for case in previous.get("benchmarks",[]) if not case["directory"].endswith("_multi")]
        manifest[name] = row
        if asset.rejected:
            write(manifest_path,manifest)
            continue
        for seed, scene, camera_sizes in scenes:
            key = f"{seed['scene']}_f{seed['frame']}"
            poses,rejections = revalidate(scene,seed,asset)
            row["placement"][key] = dict(accepted=len(poses), rejected=rejections)
            print(name,key,"passed",len(poses),rejections,flush=True)
            if not poses:
                continue
            rank,single = select_poses(scene,camera_sizes,poses)
            chosen = disjoint(scene,rank,3) if args.multi else single[:1]
            if args.multi and len(chosen)<2:
                continue
            kind = "multi" if args.multi else "single"
            case_folder = folder/f"{key}_{kind}"
            try:
                result = run_case(scene,asset,chosen,case_folder,camera_appearance)
            except ValueError as exc:
                row.setdefault("benchmark_failures", []).append(dict(scene=key, reason=str(exc)))
                print(name,key,"ERROR",exc,flush=True)
                continue
            save_camera_review(case_folder,result)
            row["benchmarks"].append(dict(directory=case_folder.relative_to(OUTPUT).as_posix(), scene=key,
                                         lidar=result["lidar_objects"], rgb=result["rgb_objects"],
                                         pose_indices=[p["index"] for p in chosen],
                                         seconds=result["seconds"], memory=result["memory"],
                                         camera_statuses=result["camera_statuses"]))
            if args.box_baseline and kind=="single" and not (OUTPUT/f"{key}_white_reference"/"result.json").is_file():
                reference = TruckAsset(args.box_baseline,clearance_variant=True)
                ref_poses,_ = revalidate(scene,seed,reference)
                ref = next((p for p in ref_poses if p["index"]==chosen[0]["index"]), None)
                if ref:
                    ref_folder = OUTPUT/f"{key}_white_reference"
                    ref_result = run_case(scene,reference,[ref],ref_folder)
                    save_camera_review(ref_folder,ref_result)
                    row["benchmarks"][-1]["same_xy_yaw_white_reference"] = ref_folder.name
            if args.multi:
                break
        write(manifest_path,manifest)


if __name__=="__main__":
    main()
