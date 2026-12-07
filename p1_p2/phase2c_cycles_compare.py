"""Prepare and compare the fixed Rusty Truck case with Blender Cycles."""
import argparse
import hashlib
import json
import struct
import subprocess
import time
from pathlib import Path

import numpy as np
import psutil
from PIL import Image, ImageDraw

from phase2b_raster import transform_points
from phase2c_asset import Candidate, ROOT, asset_path

BASE = ROOT/"runs/phase2c"
CASE = BASE/"Rusty_Truck/scene-0103_f29_single"
OUT = BASE/"cycles_compare"
ASSET = asset_path("E:/BuildPhase/assets/truck/candidates/Rusty_Truck/rusty_truck.glb")


def prepare():
    asset = Candidate(ASSET)
    case = json.loads((CASE/"result.json").read_text(encoding="utf-8"))
    assert asset.sha256 == case["mesh_sha256"]
    pose = case["geometry"][0]
    cam = case["cameras"]["CAM_FRONT"]["calibration"]
    with np.load(CASE/"lidar.npz") as d:
        lidar = d["points"][d["instance_id"]==1,:3]
    prepare_job(asset, pose, cam, lidar, OUT, OUT)


def prepare_job(asset, pose, cam, lidar, out, textures, lighting=None):
    r, t = np.asarray(cam["R"]), np.asarray(cam["t"])
    axes = np.array([1,-1,-1])
    def camera_space(v):
        return (v@r.T+t)*axes

    geometry = {}
    for i, part in enumerate(asset.parts):
        geometry[f"v{i}"] = camera_space(transform_points(part["v"],np.asarray(pose["transform"])))
        geometry[f"n{i}"] = ((part["n"]@np.asarray(pose["transform"])[:3,:3].T)@r.T)*axes
        geometry[f"uv{i}"] = part["uv"]
        geometry[f"f{i}"] = part["f"]
    p = np.array([[-7,-5],[7,-5],[7,5],[-7,5]],float)
    ab = pose["ground"]["plane_relative_center"]
    geometry["ground"] = camera_space(np.c_[p+[pose["box"]["x"],pose["box"]["y"]],p@ab[:2]+ab[2]])
    geometry["lidar"] = camera_space(lidar)
    from camera_composite_step5_v2 import xyz
    geometry["cuboid"] = camera_space(xyz(pose["box"]))
    np.savez(out/"input.npz",**geometry)
    spec = cached_material(asset,textures)
    project = dict(k=np.asarray(cam["K"]).tolist(),count=len(asset.parts),sha256=asset.sha256,
                   triangles=sum(len(p["f"]) for p in asset.parts),material=spec,lighting=lighting,
                   world_up=(r[:,2]*axes).tolist())
    (out/"calibration.json").write_text(json.dumps(project,indent=2),encoding="utf-8")


def cached_material(asset,textures):
    source = asset.source.read_bytes()
    size = struct.unpack_from("<I",source,12)[0]
    doc = json.loads(source[20:20+size])
    spec = doc["materials"][0]["extensions"]["KHR_materials_pbrSpecularGlossiness"]
    for name, key in (("diffuse","diffuseTexture"),("specular_gloss","specularGlossinessTexture")):
        info = doc["images"][doc["textures"][spec[key]["index"]]["source"]]
        view = doc["bufferViews"][info["bufferView"]]
        start = 28+size+view.get("byteOffset",0)
        payload = source[start:start+view["byteLength"]]
        digest = hashlib.sha256(payload).hexdigest()
        filename = textures/(digest+(".jpg" if info["mimeType"]=="image/jpeg" else ".png"))
        if not filename.is_file() or hashlib.sha256(filename.read_bytes()).hexdigest() != digest:
            filename.write_bytes(payload)
        spec[name+"_path"] = str(filename.resolve())
        spec[name+"_sha256"] = digest
    return spec


def prepare_layout(objects,cam,lidar,out,textures,lighting):
    from camera_composite_step5_v2 import xyz
    r,t = np.asarray(cam["R"]),np.asarray(cam["t"])
    axes = np.array([1,-1,-1])
    def camera_space(points):
        return (points@r.T+t)*axes

    geometry = dict(lidar=camera_space(lidar))
    materials, manifest, cuboids = {}, [], []
    for asset,pose in objects:
        if asset.name not in materials:
            if asset.name=="Rusty_Truck":
                materials[asset.name] = {"converted":cached_material(asset,textures)}
            else:
                cached = textures/(asset.sha256+".glb")
                if not cached.is_file() or hashlib.sha256(cached.read_bytes()).hexdigest()!=asset.sha256:
                    payload = asset.source.read_bytes()
                    if hashlib.sha256(payload).hexdigest()!=asset.sha256:
                        raise ValueError("GLB_CHANGED_AFTER_GEOMETRY_LOAD")
                    temporary = cached.with_suffix(".tmp")
                    temporary.write_bytes(payload)
                    temporary.replace(cached)
                materials[asset.name] = dict(source=str(cached.resolve()),
                                             names=[m["name"] for m in asset.materials])
        transform = np.asarray(pose["transform"])
        for part in asset.parts:
            i = len(manifest)
            geometry[f"v{i}"] = camera_space(transform_points(part["v"],transform))
            geometry[f"n{i}"] = (part["n"]@transform[:3,:3].T@r.T)*axes
            geometry[f"uv{i}"] = part["uv"]
            geometry[f"extra{i}"] = part["extra_uv"]
            geometry[f"f{i}"] = part["f"]
            manifest.append([asset.name,part["mat"]])
        cuboids.append(camera_space(xyz(pose["box"])))
    pose = objects[0][1]
    center = np.array([pose["box"]["x"],pose["box"]["y"]])
    offsets = np.vstack([[p["box"]["x"],p["box"]["y"]] for _,p in objects])-center
    lo,hi = offsets.min(0)-7,offsets.max(0)+7
    p = np.array([[lo[0],lo[1]],[hi[0],lo[1]],[hi[0],hi[1]],[lo[0],hi[1]]])
    ab = pose["ground"]["plane_relative_center"]
    geometry["ground"] = camera_space(np.c_[p+center,p@ab[:2]+ab[2]])
    geometry["cuboid"] = np.concatenate(cuboids)
    np.savez(out/"input.npz",**geometry)
    job = dict(k=np.asarray(cam["K"]).tolist(), count=len(manifest), materials=materials,
               primitives=manifest, triangles=sum(len(geometry[f"f{i}"]) for i in range(len(manifest))),
               world_up=(r[:,2]*axes).tolist(),lighting=lighting)
    (out/"calibration.json").write_text(json.dumps(job,indent=2),encoding="utf-8")


def run_blender(blender,out):
    start=time.perf_counter()
    with (out/"blender.log").open("w",encoding="utf-8") as log:
        cmd=[str(blender.resolve()),"-b","-t","6","--factory-startup","--python-exit-code","1",
             "--python",str(ROOT/"phase2c_cycles_worker.py"),"--",str(out.resolve())]
        process=subprocess.Popen(cmd,stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
        peak=0
        while process.poll() is None:
            if time.perf_counter()-start > 180:
                process.kill()
                process.wait()
                raise ValueError("CYCLES_TIMEOUT")
            try:
                peak=max(peak,psutil.Process(process.pid).memory_info().rss)
            except psutil.NoSuchProcess:
                pass
            time.sleep(.15)
    if process.returncode:
        raise ValueError("CYCLES_PROCESS_FAILED")
    return dict(wall_seconds=time.perf_counter()-start, sampled_peak_rss_mib=peak/(1024**2),
                **json.loads((out/"cycles_metrics.json").read_text()))


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--blender",type=Path,required=True)
    args=ap.parse_args()
    OUT.mkdir(exist_ok=True)
    prepare()
    performance=run_blender(args.blender,OUT)
    fg=np.asarray(Image.open(OUT/"cycles_layer.png").convert("RGBA")).astype(float)/255.
    bg=np.asarray(Image.open(CASE/"CAM_FRONT/original.jpg").convert("RGB")).astype(float)/255.
    from phase2b_appearance import to_linear,to_srgb
    alpha=fg[:,:,3:4]
    image=Image.fromarray(np.rint(255*to_srgb(to_linear(fg[:,:,:3])*alpha+to_linear(bg)*(1-alpha))).astype(np.uint8))
    image.save(OUT/"cycles_composite.png")
    old=Image.open(CASE/"CAM_FRONT/composite.png").convert("RGB")
    board=Image.new("RGB",(3200,940),(17,23,30))
    board.paste(old,(0,40));board.paste(image,(1600,40))
    draw=ImageDraw.Draw(board);draw.text((18,13),"Phase 2C CPU raster",fill="white")
    draw.text((1618,13),"Blender Cycles CPU",fill="white")
    board.save(OUT/"comparison_full.png")
    # Compare camera ray intersections on an independent pixel lattice.
    exact=np.asarray(Image.open(CASE/"CAM_FRONT/instances.png"))>0
    sample=np.load(OUT/"silhouette.npz")
    baseline=exact[sample["y"],sample["x"]];sil=sample["hits"]
    lidar_xy=sample["lidar_xy"]
    valid=(lidar_xy[:,0]>=0)&(lidar_xy[:,0]<1600)&(lidar_xy[:,1]>=0)&(lidar_xy[:,1]<900)
    old_depth=np.load(CASE/"CAM_FRONT/depth.npz")["visible_depth_m"]
    z=sample["z"]; both=np.isfinite(old_depth[sample["y"],sample["x"]])&sil
    shadow_change=np.any(np.asarray(image)!=np.asarray(Image.open(CASE/"CAM_FRONT/original.jpg")),axis=2)
    audit=dict(**performance,
               mask_iou_stride4=float((baseline&sil).sum()/(baseline|sil).sum()),
               median_surface_depth_delta_m=float(np.median(np.abs(z[both]-old_depth[sample["y"],sample["x"]][both]))),
               lidar_sample_count=int(valid.sum()),lidar_rays_hitting_blender_mesh=int((valid&sample["lidar_hits"]).sum()),
               changed_pixels_outside_original_mask=int((shadow_change&~exact).sum()))
    audit.update(json.loads((OUT/"cycles_metrics.json").read_text()))
    (OUT/"comparison_metrics.json").write_text(json.dumps(audit,indent=2),encoding="utf-8")
    print(audit)


if __name__=="__main__":
    main()
