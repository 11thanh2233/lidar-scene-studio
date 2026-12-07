"""Review-only Cycles color pass over the verified mesh visibility buffers."""
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from phase2b_appearance import to_linear, to_srgb
from phase2c_cycles_compare import ASSET, BASE, prepare_job, prepare_layout, run_blender


def lighting_for_plate(plate, raw):
    y, x = np.nonzero(raw)
    height = max(24, (y.max()-y.min())//2)
    width = max(24, (x.max()-x.min())//2)
    road = plate[y.max()+1:y.max()+1+height, max(0,x.min()-width):x.max()+width]
    values = road.reshape(-1,3)/255.
    neutral = values[(values.max(1)-values.min(1)<.18) &
                     (values.mean(1)>.12) & (values.mean(1)<.83)]
    valid = len(neutral)>=50
    reference = np.median(neutral,axis=0) if valid else np.array([.42,.42,.42])
    gain = float(np.clip(reference.mean()/.42,.8,1.18))
    chroma = np.clip(reference/reference.mean(),.89,1.11)
    return dict(ambient=.57*gain, sky=(np.array([.72,.76,.82])*chroma).tolist(),
                key=480*gain, size=12, key_rgb=(np.array([1.,.97,.92])*chroma).clip(0,1).tolist(),
                plate_reference_srgb=reference.tolist(), neutral_plate_samples=len(neutral),
                estimated_from_plate=valid, shadow_mix=.45, max_shadow_attenuation=.13)


def render_color(blender, asset, pose, camera, lidar, plate, fast, mask, depth, raw_depth, out, cache, objects=None):
    if plate.shape != (900,1600,3) or not np.any(mask):
        raise ValueError("CYCLES_NO_APPLICABLE_CAMERA")
    raw = np.isfinite(raw_depth)
    lighting = lighting_for_plate(plate,raw)
    out.mkdir(parents=True,exist_ok=True)
    cache.mkdir(parents=True,exist_ok=True)
    if objects is None:
        prepare_job(asset,pose,camera,lidar,out,cache,lighting)
    else:
        prepare_layout(objects,camera,lidar,out,cache,lighting)
    metrics = run_blender(blender,out)
    with np.load(out/"silhouette.npz") as sample:
        y,x = sample["y"],sample["x"]
        sil, baseline = sample["hits"],raw[y,x]
        union = (sil|baseline).sum()
        iou = float((sil&baseline).sum()/union) if union else 0.
        delta = float(np.median(np.abs(sample["z"][sil&baseline]-raw_depth[y,x][sil&baseline]))) if (sil&baseline).any() else None
        lidar_xy = sample["lidar_xy"]
        in_image = ((lidar_xy>=0)&(lidar_xy<[1600,900])).all(axis=1)
        lidar_hits = int((sample["lidar_hits"]&in_image).sum())
    if iou<.93 or delta is None or delta>.03 or not np.array_equal(np.isfinite(depth),mask):
        raise ValueError("CYCLES_GEOMETRY_QC_FAILED")
    with Image.open(out/"cycles_layer.png") as layer:
        fg = np.asarray(layer.convert("RGBA"))
    alpha = fg[:,:,3]/255.
    covered = float((alpha[mask]>.10).mean())
    if covered < .98:
        raise ValueError("CYCLES_VISIBLE_ALPHA_QC_FAILED")
    image = fast.copy()
    color = to_linear(fg[:,:,:3][mask]/255.)
    a = alpha[mask,None]
    image[mask] = np.rint(255*to_srgb(color*a+to_linear(fast[mask]/255.)*(1-a))).astype(np.uint8)
    support = ~raw & np.any(fast!=plate,axis=2)
    base = to_linear(plate[support]/255.)
    cast = to_linear(fg[:,:,:3][support]/255.)
    shadow = np.maximum(base*(1-lighting["max_shadow_attenuation"]),
                        base-lighting["shadow_mix"]*alpha[support,None]*np.maximum(base-cast,0))
    image[support] = np.rint(255*to_srgb(shadow)).astype(np.uint8)
    if np.any((image!=plate).any(axis=2)&~(mask|support)):
        raise ValueError("CYCLES_COMPOSITE_OUTSIDE_VERIFIED_SUPPORT")
    Image.fromarray(image).save(out/"cycles_composite.png")
    metrics.update(lighting=lighting,mask_iou_stride4=iou,median_surface_depth_delta_m=delta,
                   visible_alpha_coverage=covered,visible_instance_pixels=int(mask.sum()),
                   lidar_in_image=int(in_image.sum()),lidar_rays_hitting_mesh=lidar_hits,
                   shadow_pixels=int(((image!=plate).any(axis=2)&support).sum()),
                   shadow_srgb_max_drop=int(np.max(plate[support].astype(int)-image[support])) if support.any() else 0)
    (out/"metrics.json").write_text(json.dumps(metrics,indent=2),encoding="utf-8")
    return image,metrics


def saved_comparison(blender, case, camera, out, cache, source=ASSET):
    from phase2c_asset import Candidate
    asset = Candidate(source)
    data = json.loads((case/"result.json").read_text(encoding="utf-8"))
    if data["mesh_sha256"]!=asset.sha256:
        raise ValueError("Saved pose asset SHA mismatch")
    folder = case/camera
    plate = np.asarray(Image.open(folder/"original.jpg").convert("RGB"))
    fast = np.asarray(Image.open(folder/"composite.png").convert("RGB"))
    mask = np.asarray(Image.open(folder/"instances.png"))==1
    with np.load(case/"lidar.npz") as d:
        lidar = d["points"][d["instance_id"]==1,:3]
    with np.load(folder/"depth.npz") as d:
        result,metrics = render_color(blender,asset,data["geometry"][0],data["cameras"][camera]["calibration"],
                                      lidar,plate,fast,mask,d["visible_depth_m"],d["object_1_pre_occlusion_m"],out,cache,
                                      objects=[(asset,data["geometry"][0])] if asset.name!="Rusty_Truck" else None)
    board = Image.new("RGB",(4800,940),(17,23,30))
    draw = ImageDraw.Draw(board)
    for i,(pixels,label) in enumerate([(plate,"Original nuScenes"),(fast,"Phase 2C fast"),(result,"Cycles CPU / local lighting")]):
        board.paste(Image.fromarray(pixels),(1600*i,40))
        draw.text((1600*i+18,14),label,fill="white")
    board.save(out/"comparison_full.png")
    print(camera, metrics, flush=True)


if __name__=="__main__":
    from phase2c_cycles_compare import OUT
    blender = OUT/"blender-4.5.17-windows-x64/blender.exe"
    destination = BASE/"cycles_integration"
    for name,camera in [("scene-0796_f18_single","CAM_BACK"),("scene-0103_f29_single","CAM_FRONT")]:
        saved_comparison(blender,BASE/"Rusty_Truck"/name,camera,destination/name,destination/"textures")
