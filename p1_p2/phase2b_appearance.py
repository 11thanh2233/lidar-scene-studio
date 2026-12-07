"""CPU-only material and camera matching for the Phase 2B saved mesh poses."""
import argparse
from collections import Counter
import hashlib
from pathlib import Path
import shutil
import sys
import time
import zlib

import cv2
import numpy as np
from PIL import Image

import p2_render as p2
from phase2a_diagnostic import Scene, read, write
from phase2b_asset import TruckAsset
from phase2b_raster import render
from phase2b_validate import MemoryMeter


ROOT = Path(__file__).resolve().parent
VIEWS = {
    "scene-0103_pose_122": ["CAM_FRONT"],
    "scene-0103_pose_194": ["CAM_FRONT", "CAM_FRONT_RIGHT"],
    "scene-0796_pose_54": ["CAM_BACK"],
    "scene-0796_pose_85": ["CAM_BACK"],
    "scene-0103_three": ["CAM_FRONT"],
}
LUMA = np.array([.2126, .7152, .0722])


def to_linear(x):
    return np.where(x <= .04045, x/12.92, ((x+.055)/1.055)**2.4)


def to_srgb(x):
    x = np.clip(x, 0, 1)
    return np.where(x <= .0031308, x*12.92, 1.055*x**(1/2.4)-.055)


TEXELS = to_linear(np.arange(256, dtype=np.float32)/255.)


def sample_texture(texture, uv):
    # glTF defaults to REPEAT. Bilinear interpolation of color in linear light.
    p = (uv % 1)*[texture.shape[1], texture.shape[0]]-.5
    ij = np.floor(p).astype(int)
    frac = p-ij
    rgba = np.zeros((len(uv), 4), np.float32)
    for dy, dx in ((0, 0), (0, 1), (1, 0), (1, 1)):
        texel = texture[(ij[:, 1]+dy) % texture.shape[0], (ij[:, 0]+dx) % texture.shape[1]]
        weight = (frac[:, 0] if dx else 1-frac[:, 0])*(frac[:, 1] if dy else 1-frac[:, 1])
        rgba[:, :3] += TEXELS[texel[:, :3]]*weight[:, None]
        rgba[:, 3] += (texel[:, 3]/255.)*weight
    return rgba


def unit(value):
    return value/np.maximum(np.linalg.norm(value, axis=1, keepdims=True), 1e-7)


def estimate_camera(rgb, owner, scene, camera):
    mask = owner > 0
    near = cv2.dilate(mask.astype(np.uint8), np.ones((121, 121), np.uint8)).astype(bool) & ~mask
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
    gradient = cv2.magnitude(cv2.Sobel(gray, -1, 1, 0, scale=.125), cv2.Sobel(gray, -1, 0, 1, scale=.125))
    noise_area = near & (gradient < 4) & (gray >= 20) & (gray <= 225)
    residual = gray - cv2.GaussianBlur(gray, (5, 5), .85)
    sigma = (np.median(np.abs(residual[noise_area]))/.6745 if noise_area.sum()>64 else .70)
    # Estimate spread from dominant 1-D edges. JPEG, resampling and optics are
    # all included in this measurement, so this is an effective PSF only.
    ratio = []
    for lum, local in ((gray, near), (gray.T, near.T)):
        diff = np.abs(np.diff(lum, axis=1))
        peak, left, right = diff[:, 1:-1], diff[:, :-2], diff[:, 2:]
        use = local[:, 2:-1] & (peak >= 21) & (peak > left) & (peak > right)
        if use.any():
            ratio.extend(((left[use]+right[use])/(2*peak[use])).tolist())
    spread = float(1/np.sqrt(-2*np.log(np.clip(np.median(ratio) if ratio else .35, .1, .58))))
    smooth = float(np.clip(spread, .45, .90))
    xy, _ = p2.m.projected_points(scene.model.p, camera, rgb.shape[1], rgb.shape[0])
    road = rgb[xy[:, 1], xy[:, 0]][near[xy[:, 1], xy[:, 0]]]
    neutral_road = road[(np.ptp(road, axis=1) <= 42) & (road.mean(axis=1)>45)] if len(road) else road
    road_mid = np.median(neutral_road, axis=0)/255 if len(neutral_road)>32 else np.array([.43]*3)
    neutral = near & (np.ptp(rgb, axis=2)<32) & (gray>105) & (gray<246)
    bright_anchor = float(np.percentile(gray[neutral]/255, 85)) if neutral.sum()>64 else .66
    return dict(road_rgb=road_mid, road_sample_count=len(neutral_road),
                color_balance=np.clip(road_mid / road_mid.mean(), .90, 1.10)**.65,
                local_bright_neutral_srgb=bright_anchor,
                exposure=float(np.clip((bright_anchor/.76)**1.06, .68, 1.08)),
                noise_samples=int(noise_area.sum()), edge_samples=len(ratio),
                residual_noise_srgb_levels=float(np.clip(sigma, .28, 2.2)),
                psf_sigma_px=smooth)


class MaterialAppearance:
    def __init__(self, camera, context):
        self.camera = camera
        self.context = context
        self.drawn = Counter()
        self.light = unit(np.array([[.25, -.30, .92]]))[0]

    def shade(self, asset, layer):
        rgba = np.zeros((*layer.depth.shape, 4), np.float32)
        for index in np.unique(layer.material):
            if index < 0:
                continue
            select = layer.material == index
            y, x = np.nonzero(select)
            self.drawn[int(index)] += len(x)
            material = asset.materials[index]
            properties = material["pbrMetallicRoughness"]
            texture, factor = asset.texture(int(index))
            texel = sample_texture(texture, layer.uv[select])
            albedo = texel[:, :3]*factor[:3]
            normal = unit(layer.normal[select])
            _, rays = p2.rays(self.camera, np.c_[x, y])
            view = -unit(rays)
            normal = np.where((np.sum(normal*view, axis=1)<0)[:, None], -normal, normal)
            normal_light = np.clip(normal@self.light, 0, 1)
            normal_view = np.clip(np.sum(normal*view, axis=1), 0, 1)
            up = .5+.5*normal[:, 2]
            roughness = float(properties.get("roughnessFactor", 1))
            metal = float(properties.get("metallicFactor", 1))
            spec_factor = np.asarray(material.get("extensions", {}).get("KHR_materials_specular", {})
                                     .get("specularColorFactor", [1, 1, 1]))
            f0 = np.clip(.04*spec_factor*(1-metal)+albedo*metal, 0, 1)
            half_angle = unit(view+self.light)
            half_cos = np.clip(np.sum(normal*half_angle, axis=1), 0, 1)
            mirror_sky = np.clip((2*normal*normal_view[:, None]-view)[:, 2], 0, 1)
            fresnel = f0 + (1-f0)*(1-normal_view[:, None])**5
            specular = fresnel*(.07 + .16*mirror_sky[:, None]
                                + .19*normal_light[:, None]*half_cos[:, None]**(2+28*(1-roughness)**2))
            # A small fill term tied to nearby road and a sky-facing term.
            # Artistic environment approximation, no inferred sun azimuth.
            lighting = .46+.16*up+.18*normal_light
            ground_fill = .025*to_linear(self.context["road_rgb"])*(1-up[:, None])
            color = albedo*lighting[:, None]*(1-.65*metal)+specular+ground_fill
            color *= self.context["exposure"]*self.context["color_balance"]
            srgb = to_srgb(color)
            # A bounded response adjustment reduces the overly clean digital
            # black level while keeping painted colors texture-driven.
            haze = np.clip(.018+.0025*layer.depth[select], .018, .07)
            ambient = .36+.22*self.context["road_rgb"]
            srgb = srgb*(1-haze[:, None])+ambient*haze[:, None]
            rgba[select, :3] = np.clip(srgb, 0, 1)
            rgba[select, 3] = texel[:, 3]*factor[3] if material.get("alphaMode") == "BLEND" else 1
        return rgba


def measured_shadows(scene, rgb, owner, camera, geometry):
    opacity = np.zeros(owner.shape, np.float32)
    h, w = owner.shape
    for i, pose in enumerate(geometry, 1):
        if not (owner==i).any():
            continue
        box = pose["box"]
        center = np.array([box["x"], box["y"]])
        plane = np.array(pose["ground"]["plane_relative_center"])
        span = np.array([box["length"]*.58, box["width"]*.65])
        transform = np.asarray(pose["transform"])
        rotation = transform[:2, :2]
        loc = (np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]])*span) @ rotation.T
        q = p2.m.camera_xyz(np.c_[loc+center, loc@plane[:2]+plane[2]], camera)
        if (q[:, 2]<p2.m.NEAR_PLANE_M).any():
            continue
        polygon = p2.m.uv(q, camera)
        low = np.maximum(np.floor(polygon.min(axis=0)).astype(int), [0, 0])
        high = np.minimum(np.ceil(polygon.max(axis=0)).astype(int)+1, [w, h])
        if np.any(high<=low):
            continue
        y, x = np.mgrid[low[1]:high[1], low[0]:high[0]]
        xy = np.c_[x.ravel(), y.ravel()]
        origin, rays = p2.rays(camera, xy)
        divisor = rays[:, 2]-rays[:, :2]@plane[:2]
        depth = np.divide(plane[2]+(origin[:2]-center)@plane[:2]-origin[2], divisor,
                          out=np.full(len(rays), -1.), where=np.abs(divisor)>1e-7)
        road = origin[:2]+rays[:, :2]*depth[:, None]
        local = (road-center) @ rotation
        footprint = (local/(span*.66))**2
        shade = .24*np.exp(-1.4*footprint.sum(axis=1))
        for point in pose["wheel_points_lidar_m"].values():
            delta = (road-np.asarray(point[:2]))@rotation
            shade = np.maximum(shade, .39*np.exp(-.5*((delta/[.19, .14])**2).sum(axis=1)))
        safe = (depth>1.) & ((np.abs(local)<=span).all(axis=1)) & (owner[y.ravel(), x.ravel()]==0)
        safe &= shade >= .011
        for other in scene.frame["boxes"]:
            if safe.any():
                idx = np.flatnonzero(safe)
                block = p2.box_ray_depth(origin, rays[idx], other)<depth[idx]+p2.DEPTH_MARGIN
                safe[idx[block]] = False
        # Real sparse returns that are demonstrably ahead of the ground are
        # protected even when no annotated box explains the foreground.
        pixel, distance = p2.m.projected_points(scene.obstacles, camera, w, h)
        inside = ((pixel>=low)&(pixel<high)).all(axis=1)
        tile = np.zeros(x.shape, np.uint8)
        ix = pixel[inside]-low
        occludes = distance[inside]+p2.DEPTH_MARGIN < depth.reshape(x.shape)[ix[:, 1], ix[:, 0]]
        tile[ix[occludes, 1], ix[occludes, 0]] = 1
        safe &= ~cv2.dilate(tile, np.ones((5, 5), np.uint8)).ravel().astype(bool)
        opacity[y.ravel()[safe], x.ravel()[safe]] = np.maximum(opacity[y.ravel()[safe], x.ravel()[safe]], shade[safe])
    shadowed = rgb.copy()
    mask = opacity>0
    shadowed[mask] = np.rint(rgb[mask].astype(float)*(1-opacity[mask, None])).astype(np.uint8)
    return shadowed, mask


def camera_response(mesh_rgb, original, owners, context, seed):
    mask = owners>0
    value = mesh_rgb.astype(np.float32)
    response = original.copy()
    # Filter each visible layer independently to avoid contaminating pixels
    # across two overlapping instances. The stored instance map is untouched.
    sigma = context["psf_sigma_px"]
    for i in np.unique(owners[mask]):
        own = owners==i
        coverage = cv2.GaussianBlur(own.astype(np.float32), (7, 7), sigma)
        color = cv2.GaussianBlur(value*own[:, :, None], (7, 7), sigma)
        # Exact geometry is retained. Subpixel RGB blends only on the inside
        # of the silhouette; a neighboring object uses its own geometry.
        boundary = original[own].astype(np.float32)
        adjacent_obj = cv2.dilate((mask & ~own).astype(np.uint8), np.ones((3, 3),np.uint8)).astype(bool)
        support = coverage[own, None]
        boundary[adjacent_obj[own]] = value[own][adjacent_obj[own]]
        filtered = color[own]+boundary*(1-support)
        rng = np.random.default_rng([seed, int(i)])
        noise = rng.normal(0, context["residual_noise_srgb_levels"], (len(filtered), 1))
        response[own] = np.clip(np.rint(filtered+noise), 0, 255).astype(np.uint8)
    return response


def input_fingerprints(paths):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def compare(scene, asset, case, cam_name, out):
    source = case/cam_name
    out.mkdir(parents=True, exist_ok=True)
    result = read(case/"result.json")
    camera = result["cameras"][cam_name]["calibration"]
    original = p2.rgb(Path(scene.frame["cams"][cam_name]["path"]))
    before = p2.rgb(source/"composite.png")
    owner = np.array(Image.open(source/"instances.png"))
    geometry_files = [source/"instances.png", source/"depth.npz", case/"result.json", case/"lidar.npz"]
    hashes = input_fingerprints(geometry_files)
    with np.load(source/"depth.npz", allow_pickle=False) as data:
        baseline_depth = {key: data[key] for key in data.files}
    start = time.perf_counter()
    context = estimate_camera(original, owner, scene, camera)
    model = MaterialAppearance(camera, context)
    textured = original.copy()
    with MemoryMeter() as memory:
        render_time = 0.
        with_depth = []
        for i, pose in enumerate(result["geometry"], 1):
            key = f"object_{i}_pre_occlusion_m"
            if key not in baseline_depth or not (owner==i).any():
                continue
            timer = time.perf_counter()
            color, depth, _ = render(asset, np.asarray(pose["transform"]), camera, original, appearance=model)
            assert np.array_equal(baseline_depth[key], depth), key
            pixels = owner==i
            assert np.array_equal(baseline_depth["visible_depth_m"][pixels], depth[pixels]), key
            textured[pixels] = color[pixels]
            with_depth.append(i)
            render_time += time.perf_counter()-timer
        assert set(with_depth) == set(np.unique(owner[owner>0]))
        shadowed, shadow = measured_shadows(scene, original, owner, camera, result["geometry"])
        final = camera_response(textured, shadowed, owner, context, zlib.crc32(cam_name.encode()))
    elapsed = time.perf_counter()-start
    assert input_fingerprints(geometry_files)==hashes
    assert np.array_equal(original[(owner==0)&~shadow], final[(owner==0)&~shadow])
    assert np.array_equal(np.isfinite(baseline_depth["visible_depth_m"]), owner>0)
    shutil.copyfile(source/"composite.png", out/"before.png")
    Image.fromarray(final).save(out/"after.png")
    Image.fromarray((shadow*255).astype(np.uint8)).save(out/"shadow_mask.png")
    foreground = owner>0
    boundary = foreground & ~cv2.erode(foreground.astype(np.uint8), np.ones((3, 3),np.uint8)).astype(bool)
    luma = lambda image: cv2.cvtColor(image, cv2.COLOR_RGB2GRAY).astype(np.float32)
    brightness = lambda image: np.percentile(luma(image)[foreground], [10, 50, 90]).tolist()
    edge = lambda image: float(np.mean(np.abs(cv2.Laplacian(luma(image), -1))[boundary]))
    return dict(case=case.name, camera=cam_name, size=list(owner.shape[::-1]), geometry_fingerprints=hashes,
                render_depth_bitwise_identical=True, geometry_inputs_bitwise_unchanged=True,
                true_object_pixels=int(foreground.sum()), shadow_pixels=int(shadow.sum()),
                before_luma_percentiles=brightness(before), after_luma_percentiles=brightness(final),
                before_boundary_laplacian=edge(before), after_boundary_laplacian=edge(final),
                material_raster_pixels=model.drawn, context=context,
                raw_camera_seconds=result["cameras"][cam_name]["seconds"],
                enhanced_raster_seconds=render_time, enhanced_total_seconds=elapsed, memory=memory.read())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--asset", type=Path, required=True)
    parser.add_argument("--cases", nargs="+", choices=tuple(VIEWS))
    args = parser.parse_args()
    sys.path.insert(0, str(args.project))
    import core
    import insert
    import maps

    cv2.setNumThreads(2)
    ds = core.load_ds(args.project/"data"/"nusc.json")
    asset = TruckAsset(args.asset, clearance_variant=True)
    baseline = ROOT/"runs"/"phase2b"
    directory = baseline/"appearance"
    directory.mkdir(exist_ok=True)
    scenes = {}
    index = directory/"comparison.json"
    results = read(index) if args.cases and index.exists() else []
    for case in args.cases or VIEWS:
        name = case[:10]
        if name not in scenes:
            placement = read(baseline/f"{name}_placement.json")
            scenes[name] = Scene(core, insert, maps, ds, placement["fid"])
        for camera in VIEWS[case]:
            result = compare(scenes[name], asset, baseline/case, camera, directory/case/camera)
            results = [r for r in results if (r["case"], r["camera"]) != (case, camera)]+[result]
            write(index, results)
            print(case, camera, round(result["enhanced_total_seconds"], 2),
                  result["before_luma_percentiles"], result["after_luma_percentiles"], flush=True)


if __name__ == "__main__":
    main()
