"""Bounded offline complete-mesh experiment on the saved Phase 2A positions."""
import argparse
from collections import Counter
from itertools import combinations
import math
from pathlib import Path
import shutil
import sys
import threading
import time

import cv2
import numpy as np
import psutil
from PIL import Image, ImageDraw
from scipy.spatial import cKDTree

import phase2a_diagnostic as audit
import p2_render as p2
from phase2b_asset import TruckAsset, require
from phase2b_raster import clip_triangle, pose_matrix, render, transform_points


ROOT = Path(__file__).resolve().parent
SCENES = ("scene-0103", "scene-0796")
CONTACT_MARGIN_M = .04


class MemoryMeter:
    def __enter__(self):
        self.process = psutil.Process()
        self.start_rss = self.peak_rss = self.process.memory_info().rss
        self.stop = threading.Event()
        self.worker = threading.Thread(target=self.poll, daemon=True)
        self.worker.start()
        return self

    def poll(self):
        while not self.stop.wait(.025):
            self.peak_rss = max(self.peak_rss, self.process.memory_info().rss)

    def __exit__(self, *_):
        self.stop.set()
        self.worker.join()

    def read(self):
        return dict(start_rss_mib=self.start_rss/1048576, sampled_peak_rss_mib=self.peak_rss/1048576,
                    sampled_extra_peak_mib=(self.peak_rss-self.start_rss)/1048576, period_ms=25)


def revalidate(scene, row, asset):
    keep = []
    rejected = Counter()
    dimensions = dict(zip(("length", "width", "height"), asset.size))
    body = np.concatenate([p["v"][np.unique(p["f"])] for p in asset.parts
                           if not (p["name"].endswith(" - Tyres") and p["name"].startswith("Wheel, "))])
    tread = np.vstack([row[1] for row in asset.contacts.values()])
    contacts = [dict(xy_local_m=p[:2], z_relative_to_box_m=p[2]-asset.size[2]/2)
                for p, _ in asset.contacts.values()]
    for index, saved in enumerate(row["physical_grid"]["valid_poses"]):
        box = dict(saved, **dimensions)
        x, y = box["x"], box["y"]
        ground_z = scene.g.z(x, y)
        box["z"] = ground_z + asset.size[2]/2
        try:
            yaw = scene.lanes.closest(x, y, box["yaw"])
            require(yaw is not None and abs(scene.lanes.difference(box["yaw"], yaw)) <= scene.lanes.MAX_DEVIATION,
                    "LANE_HEADING_UNVERIFIED")
            require(scene.g.on_road(box) and scene.model.exact_road(box), "MESH_FOOTPRINT_OFF_ROAD")
            require(not scene.collisions(box), "MESH_OVERLAP_EGO_OR_ANNOTATION")
            _, ground = scene.model.plan(box, {"gz": ground_z}, scene.insert.MAX_DZ, contacts)
            box["z"] += ground["dz_total_m"]
            transform = pose_matrix(box)
            require(scene.occupied(box) <= scene.insert.FREE_K, "LIDAR_OCCUPIED_VOLUME")
            coeff, inliers, _ = scene.model.surface(box)
            world_tread = transform_points(tread, transform)
            distances = cKDTree(inliers).query(world_tread[:, :2])[0]
            tread_gaps = world_tread[:, 2]-((world_tread[:, :2]-[x, y]) @ coeff[:2]+coeff[2])
            require(distances.max() <= 2.5, "TREAD_UNSUPPORTED_BY_RETURNS")
            require(np.abs(tread_gaps).max() <= CONTACT_MARGIN_M, "TREAD_NEEDS_PITCH_ROLL")
            world_body = transform_points(body, transform)
            bottom_clearance = (world_body[:, 2]-((world_body[:, :2]-[x, y]) @ coeff[:2]+coeff[2])).min()
            require(bottom_clearance >= 0, "NON_TYRE_PENETRATES_ROAD")
        except ValueError as exc:
            rejected[str(exc)] += 1
            continue
        world_contacts = {name: transform_points(p, transform) for name, (p, _) in asset.contacts.items()}
        keep.append(dict(index=index, box=box, transform=transform, ground=ground,
                         max_tread_support_distance_m=float(distances.max()),
                         min_non_tyre_clearance_m=float(bottom_clearance),
                         tread_gaps_m=[float(tread_gaps.min()), float(tread_gaps.max())],
                         wheel_points_lidar_m=world_contacts))
    assert len(keep)+sum(rejected.values()) == len(row["physical_grid"]["valid_poses"])
    return keep, rejected


def estimate_view(scene, cameras, pose):
    box = pose["box"]
    best = 0.
    for name, cam in scene.frame["cams"].items():
        w, h = cameras[name]
        projection = p2.projection(box, cam, w, h)
        if projection is None:
            continue
        x1, y1, x2, y2 = projection["roi"]
        xs, ys = np.meshgrid(np.linspace(x1+.15*(x2-x1), x2-.15*(x2-x1), 7),
                             np.linspace(y1+.15*(y2-y1), y2-.15*(y2-y1), 7))
        xy = np.c_[xs.ravel(), ys.ravel()]
        origin, dirs = p2.rays(cam, xy)
        target = p2.box_ray_depth(origin, dirs, box)
        hits = np.isfinite(target)
        foreground = np.zeros(len(xy), bool)
        for other in scene.frame["boxes"]:
            foreground |= p2.box_ray_depth(origin, dirs, other)+p2.DEPTH_MARGIN < target
        coverage = (hits & ~foreground).mean()
        edge = min(x1, y1, w-x2, h-y2) < 8
        area = p2.m.area(projection["roi"])
        # Prefer legible, mostly unobstructed views and leave image margins.
        score = min(area, 240000)/240000 * coverage * (.32 if edge else 1.)
        best = max(best, score)
    pose["selection_score"] = best
    return best


def select_poses(scene, cameras, positions):
    for pose in positions:
        estimate_view(scene, cameras, pose)
    rank = sorted(positions, key=lambda p: (p["selection_score"],
                                             -max(map(abs, p["tread_gaps_m"]))), reverse=True)
    best = rank[0]
    first = best["box"]
    alternatives = [p for p in rank[1:] if p["selection_score"] >= best["selection_score"]*.50
                    and math.hypot(p["box"]["x"]-first["x"], p["box"]["y"]-first["y"]) >= 1.5]
    second = max(alternatives, key=lambda p: abs(scene.lanes.difference(p["box"]["yaw"], first["yaw"])),
                 default=None)
    return rank, [best]+([second] if second else [])


def disjoint(scene, rank, count):
    layouts = []
    for order in (rank, sorted(rank, key=lambda p: p["box"]["x"]),
                  sorted(rank, key=lambda p: -p["box"]["x"]),
                  sorted(rank, key=lambda p: p["box"]["y"]),
                  sorted(rank, key=lambda p: -p["box"]["y"])):
        active = []
        for pose in order:
            if all(not scene.core.bev_overlap(pose["box"], p["box"], scene.insert.GAP) for p in active):
                active.append(pose)
        layouts.append(sorted(active, key=lambda p: p["selection_score"], reverse=True)[:count])
    best = max(layouts, key=lambda poses: (len(poses), sum(p["selection_score"] for p in poses)))
    if count == 3 and len(best) < 3:
        # Verify that a greedy shortfall did not miss any recorded triple.
        compatible = {(i, j) for i, j in combinations(range(len(rank)), 2)
                      if not scene.core.bev_overlap(rank[i]["box"], rank[j]["box"], scene.insert.GAP)}
        for i, j, k in combinations(range(len(rank)), 3):
            if (i, j) in compatible and (i, k) in compatible and (j, k) in compatible:
                return [rank[i], rank[j], rank[k]]
    return best


def triangle_tree(vertices, faces):
    """AABB hierarchy in normalized asset coordinates, with original triangles."""
    triangles = vertices[faces]
    centroids = triangles.mean(axis=1)
    def build(indices):
        bounds = triangles[indices].reshape(-1,3)
        lo,hi = bounds.min(axis=0),bounds.max(axis=0)
        if len(indices)<=128:
            return lo,hi,faces[indices]
        axis = np.argmax(hi-lo)
        half = len(indices)//2
        order = np.argpartition(centroids[indices,axis],half)
        return lo,hi,[build(indices[order[:half]]),build(indices[order[half:]])]
    return build(np.arange(len(faces)))


def cast_asset_tree(part, transform, directions):
    import mesh

    if "_ray_tree" not in part:
        part["_ray_tree"] = triangle_tree(part["v"],part["f"])
    # Rotate rays into the asset frame about the original LiDAR origin.
    rotation = transform[:3,:3]
    origin = -transform[:3,3] @ rotation
    rays = directions @ rotation
    parallel = np.abs(rays)<=1e-12
    inverse = 1/np.where(parallel,1.,rays)
    vertices = part["v"]-origin
    result = np.full(len(rays),np.inf)
    def visit(node, indices):
        lo,hi,children = node
        zero = parallel[indices]
        feasible = ~(zero & ((origin<lo)|(origin>hi))).any(axis=1)
        a,b = (lo-origin)*inverse[indices], (hi-origin)*inverse[indices]
        start = np.where(zero,-np.inf,np.minimum(a,b)).max(axis=1)
        end = np.where(zero,np.inf,np.maximum(a,b)).min(axis=1)
        indices = indices[feasible & (end>=np.maximum(start,0.)) & (start<=result[indices])]
        if not len(indices):
            return
        if isinstance(children,list):
            for child in children:
                visit(child,indices)
        else:
            result[indices] = np.minimum(result[indices],mesh.cast(vertices,children,rays[indices]))
    visit(part["_ray_tree"],np.arange(len(rays)))
    return result


def raycast_scene(scene, asset, poses):
    import mesh

    points = scene.points
    scan_range = np.linalg.norm(points[:, :3], axis=1)
    finite = np.isfinite(scan_range) & (scan_range > 1.)
    rays = points[finite, :3].astype(float)/scan_range[finite, None]
    inverse = 1/np.where(np.abs(rays) > 1e-12, rays, 1e-12)
    near = scan_range[finite].astype(float)
    owner = np.zeros(len(near), dtype=np.uint8)
    hits_per_asset = []
    for index, pose in enumerate(poses, 1):
        instance = pose.get("object_id", index)
        mesh_asset = asset[pose["asset"]] if isinstance(asset,dict) else asset
        hit_depth = np.full(len(near), np.inf)
        for part in mesh_asset.parts:
            if len(part["f"])>2048:
                hit_depth = np.minimum(hit_depth,cast_asset_tree(part,pose["transform"],rays))
                continue
            world = transform_points(part["v"], pose["transform"])
            active = world[np.unique(part["f"])]
            a = active.min(axis=0)*inverse
            b = active.max(axis=0)*inverse
            entry = np.minimum(a, b).max(axis=1)
            exit = np.maximum(a, b).min(axis=1)
            candidates = np.flatnonzero(exit >= np.maximum(entry, .5))
            if not len(candidates):
                continue
            distance = mesh.cast(world, part["f"], rays[candidates])
            hit_depth[candidates] = np.minimum(distance, hit_depth[candidates])
        hits_per_asset.append(int(np.isfinite(hit_depth).sum()))
        win = hit_depth+.015 < near
        near[win] = hit_depth[win]
        owner[win] = instance
    cloud = points.copy()
    mask = np.flatnonzero(finite)[owner > 0]
    cloud[mask, :3] = rays[owner > 0] * near[owner > 0, None]
    cloud[mask, 3] = 0
    object_ids = np.zeros(len(points), np.uint8)
    object_ids[mask] = owner[owner > 0]
    counts = []
    for index, pose in enumerate(poses, 1):
        instance = pose.get("object_id",index)
        visible = cloud[object_ids==instance]
        require(len(visible)>0, "NO_RECORDED_RAY_HITS_VISIBLE_TRUCK")
        assert scene.core.in_box(visible, pose["box"], .00002).all()
        counts.append(dict(id=instance, candidate_index=pose["index"], mesh_ray_hits=hits_per_asset[index-1],
                           accepted_returns=len(visible), rings=int(len(np.unique(visible[:, 4])))))
    return cloud, object_ids, counts


def projected_support(points, cam, depth):
    h, w = depth.shape
    xy, measured = p2.m.projected_points(points, cam, w, h)
    if not len(xy):
        return dict(projected=0)
    mask = np.isfinite(depth)
    expanded = cv2.dilate(mask.astype(np.uint8), np.ones((3, 3), np.uint8))
    z = depth[xy[:, 1], xy[:, 0]]
    on_mask = np.isfinite(z)
    residual = measured[on_mask]-z[on_mask]
    return dict(projected=len(xy), silhouette_support=float(expanded[xy[:, 1], xy[:, 0]].mean()),
                first_surface_within_015_m=int((np.abs(residual)<=.15).sum()),
                behind_camera_mesh_surface_over_015_m=int((residual>.15).sum()),
                ahead_of_camera_mesh_surface_over_015_m=int((residual<-.15).sum()))


def silhouette_components(mask):
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
    areas = stats[1:, cv2.CC_STAT_AREA]
    return dict(largest_component_fraction=float(areas.max()/mask.sum()),
                disconnected_components_over_8_px=int((areas>8).sum()))


def outside_from_mesh_bounds(asset, transform, cam, width, height):
    points = p2.m.camera_xyz(transform_points(asset.used_vertices, transform), cam)
    if np.min(points[:, 2]) < p2.m.NEAR_PLANE_M:
        return None  # Bounding pixels are valid only on one side of the near plane.
    pixels = p2.m.uv(points, cam)
    lo, hi = pixels.min(axis=0), pixels.max(axis=0)
    if np.any(hi < 0) or np.any(lo >= [width, height]):
        return [*lo, *hi]
    return None


def render_camera(scene, asset, poses, cam, background, cloud, owners, appearance=None):
    records = []
    layers = []
    raw_depths = {}
    h, w = background.shape[:2]
    poses_by_id = {}
    for index, pose in enumerate(poses, 1):
        instance = pose.get("object_id",index)
        poses_by_id[instance] = pose
        mesh_asset = asset[pose["asset"]] if isinstance(asset,dict) else asset
        shader = appearance[pose["asset"]] if isinstance(appearance,dict) else appearance
        box = pose["box"]
        pr = p2.projection(box, cam, w, h)
        row = dict(id=instance, candidate_index=pose["index"], box=box)
        records.append(row)
        if pr is None:
            row["status"] = "OUT_OF_VIEW"
            continue
        row["roi_xyxy"] = pr["roi"]
        outside = outside_from_mesh_bounds(mesh_asset, pose["transform"], cam, w, h)
        if outside is not None:
            row.update(status="OUT_OF_VIEW", reason="MESH_BOUNDS_OUTSIDE_IMAGE_DESPITE_CUBOID_ROI",
                       mesh_bounds_px=outside)
            continue
        try:
            image, depth, metrics = render(mesh_asset, pose["transform"], cam, background, appearance=shader)
            raw = np.isfinite(depth)
            pixel_count = int(raw.sum())
            row.update(metrics, rendered_silhouette_pixels=pixel_count)
            if pixel_count:
                raw_depths[instance] = depth
            require(pixel_count >= 32, "EMPTY_OR_TINY_MESH_SILHOUETTE")
            row.update(silhouette_components(raw))
            row["touches_image_edge"] = bool(raw[0].any() or raw[-1].any()
                                             or raw[:, 0].any() or raw[:, -1].any())
            row["lidar_rgb"] = projected_support(cloud[owners==instance], cam, depth)
            support = row["lidar_rgb"]
            require(support["projected"] < 3 or support["silhouette_support"] >= .85,
                    "INSUFFICIENT_PROJECTED_RAY_SILHOUETTE_SUPPORT")
            clip = getattr(shader, "clip_foreground", p2.clip_foreground)
            visible, qc = clip(background, cam, box, pr, scene.frame["boxes"], scene.obstacles, raw, depth)
            row.update(qc)
            xy, z = p2.m.projected_points(scene.obstacles, cam, w, h)
            py, px = xy[:, 1], xy[:, 0]
            nearer = visible[py, px] & (z+p2.DEPTH_MARGIN < depth[py, px])
            row["unresolved_closer_lidar_pixels"] = int(np.unique(xy[nearer], axis=0).shape[0])
            require(not nearer.any(), "UNRESOLVED_NEARER_LIDAR_FOREGROUND_EXACT_MESH_DEPTH")
            layers.append((row, image, visible, depth))
        except ValueError as exc:
            row.update(status="RENDER_FAILED", reason=str(exc))

    depth_final = np.full((h, w), np.inf, np.float32)
    instance_map = np.zeros((h, w), np.uint8)
    for row, _, mask, depth in layers:
        wins = mask & (depth < depth_final)
        depth_final[wins] = depth[wins]
        instance_map[wins] = row["id"]
    preview = background.copy()
    shadow_layers = []
    for row, image, mask, _ in layers:
        owned = instance_map == row["id"]
        count = int(owned.sum())
        real = row["real_occluded_pixels"]
        uncertain = row.get("uncertain_foreground_pixels",0)
        synthetic = int(mask.sum())-count
        assert count+real+synthetic+uncertain == row["rendered_silhouette_pixels"]
        row.update(status=("VISIBLE_RENDERED" if count and real+synthetic+uncertain == 0 else
                           "PARTIALLY_OCCLUDED" if count and real+synthetic else
                           "VISIBLE_WITH_UNCERTAIN_FOREGROUND" if count else
                           "RENDER_FAILED" if uncertain else "FULLY_OCCLUDED"),
                   visible_pixels=count, synthetic_occluded_pixels=synthetic,
                   visibility_fraction=count/row["rendered_silhouette_pixels"])
        if not count and uncertain:
            row["reason"] = "NO_VISIBLE_PIXELS_WITH_UNRESOLVED_FOREGROUND"
        preview[owned] = image[owned]
        pose = poses_by_id[row["id"]]
        points = np.stack(list(pose["wheel_points_lidar_m"].values()))
        xy, _ = p2.m.projected_points(points, cam, w, h)
        row["projected_wheel_contact_count"] = len(xy)
        shadow_layers.append((dict(box=row["box"], fixed_ground=pose["ground"],
                                   target_wheel_contact=dict(contacts_in_frame=len(xy))), owned))
    p2.contact_shadows(background, preview, cam, shadow_layers, scene.frame["boxes"], scene.obstacles)
    return preview, depth_final, instance_map, raw_depths, records


def plot_lidar(scene, poses, cloud, owners, out):
    colors = np.asarray([[106, 119, 132], [50, 220, 255], [255, 173, 75], [127, 236, 138]], np.uint8)
    image = np.full((800, 800, 3), [15, 22, 29], np.uint8)
    radius = max(22., max(math.hypot(p["box"]["x"], p["box"]["y"]) for p in poses)+6.)
    pixels = lambda xy: np.rint(400-xy[:, [1, 0]]*(375/radius)).astype(int)
    xy = pixels(cloud[:, :2])
    pixels_in = ((xy>=0) & (xy<800)).all(axis=1)
    original = pixels_in & (owners == 0)
    image[xy[original, 1], xy[original, 0]] = colors[0]
    for i, pose in enumerate(poses, 1):
        visible = pixels_in & (owners == i)
        for x, y in xy[visible]:
            cv2.circle(image, (int(x), int(y)), 2, tuple(map(int, colors[i])), -1)
        hull = pixels(scene.core.corners(pose["box"]))
        cv2.polylines(image, [hull], True, tuple(map(int, colors[i])), 2, cv2.LINE_AA)
    cv2.drawMarker(image, (400, 400), (255, 255, 255), cv2.MARKER_TRIANGLE_UP, 12)
    cv2.putText(image, "LiDAR BEV | mesh returns in color | X forward", (18, 34),
                cv2.FONT_HERSHEY_SIMPLEX, .62, (240, 244, 248), 1, cv2.LINE_AA)
    Image.fromarray(image).save(out)


def contact_review(raw, variant, output):
    # Geometry-only diagnostics, shown independently of the camera experiments.
    fig, axes = audit.plt.subplots(1, 2, figsize=(12, 5), constrained_layout=True)
    for ax, mesh, title in zip(axes, (raw, variant), ("GLB gốc", "Biến thể bỏ khối trụ")):
        node_names = set(mesh.contacts)
        for part in mesh.parts:
            points = part["v"][np.unique(part["f"])]
            if part["name"].endswith(" - Tyres"):
                ax.scatter(points[:, 0], points[:, 2], s=1, c="#151e25")
            elif part["name"].startswith("Chassis - Chassis"):
                ax.scatter(points[:, 0], points[:, 2], s=4, c="#f28b42")
        for name in sorted(node_names):
            center, tread = mesh.contacts[name]
            ax.scatter(tread[:, 0], tread[:, 2], s=12, c="#21ae91")
            ax.scatter(center[0], center[2], s=80, marker="x", c="#de2d30")
        ax.axhline(0, color="#db2d30", lw=1)
        ax.set(xlim=(1.8, 3.1), ylim=(-.083, .94), xlabel="x dọc thân xe (m)",
               ylabel="z tính từ đáy lốp (m)", title=title, aspect="equal")
    fig.savefig(output/"asset_front_tread_clearance.png", dpi=150)
    audit.plt.close(fig)

    # Actual textured views for checking the complete exterior of the asset.
    transform = np.eye(4)
    target = np.array([0., 0., 1.55])
    panel = Image.new("RGB", (1000, 720), (234, 237, 239))
    for i, eye in enumerate(([10., -8., 4.2], [-10., 8., 4.2], [1., 11., 2.8], [1., -10., 6.])):
        eye = np.asarray(eye)
        forward = target-eye
        forward /= np.linalg.norm(forward)
        right = np.cross(forward, [0, 0, 1])
        right /= np.linalg.norm(right)
        rot = np.stack([right, np.cross(forward, right), forward])
        cam = dict(K=[[565, 0, 250], [0, 565, 176], [0, 0, 1]], R=rot, t=-rot @ eye)
        rgb, _, _ = render(variant, transform, cam, np.full((360, 500, 3), 242, np.uint8))
        img = Image.fromarray(rgb)
        draw = ImageDraw.Draw(img)
        for _, (point, _) in variant.contacts.items():
            u, v = p2.m.uv(p2.m.camera_xyz(point[None, :], cam), cam)[0]
            draw.ellipse((u-4, v-4, u+4, v+4), outline=(238, 45, 49), width=2)
        panel.paste(img, ((i % 2)*500, (i // 2)*360))
    panel.save(output/"asset_textured_views.jpg", quality=93)


def run_case(scene, asset, poses, output, appearance_factory=None):
    output.mkdir(parents=True, exist_ok=True)
    with MemoryMeter() as mem:
        started = time.perf_counter()
        cloud, owners, stats = raycast_scene(scene, asset, poses)
        lidar_s = time.perf_counter()-started
        np.savez_compressed(output/"lidar.npz", points=cloud, instance_id=owners)
        plot_lidar(scene, poses, cloud, owners, output/"lidar_bev.png")
        camera_data = {}
        for camera, camera_meta in scene.frame["cams"].items():
            start_camera = time.perf_counter()
            before = p2.rgb(Path(camera_meta["path"]))
            appearance = appearance_factory(scene, asset, poses, camera_meta, before) if appearance_factory else None
            final, depth, instance, raw_depths, rows = render_camera(
                scene, asset, poses, camera_meta, before, cloud, owners, appearance)
            if appearance:
                final = appearance.finish_camera(scene, poses, camera_meta, before, final, instance)
            camera_s = time.perf_counter()-start_camera
            out = output/camera
            out.mkdir(exist_ok=True)
            shutil.copyfile(camera_meta["path"], out/"original.jpg")
            Image.fromarray(final).save(out/"composite.png")
            Image.fromarray(instance).save(out/"instances.png")
            planes = {"visible_depth_m": depth, **{f"object_{i}_pre_occlusion_m": arr
                                                   for i, arr in raw_depths.items()}}
            np.savez_compressed(out/"depth.npz", **planes)
            for i, plane in raw_depths.items():
                Image.fromarray((np.isfinite(plane)*255).astype(np.uint8)).save(out/f"object_{i}_unoccluded_mask.png")
            visible = instance>0
            assert np.array_equal(np.isfinite(depth), visible)
            camera_data[camera] = dict(seconds=camera_s, records=rows,
                                       changed_pixels=int(np.any(final!=before, axis=2).sum()),
                                       calibration={key: camera_meta[key] for key in ("K", "R", "t")})
            print(output.name, camera, [(r["id"],r["status"],r.get("reason","")) for r in rows],
                  round(camera_s, 2), flush=True)
        assert len(camera_data) == 6 and all(len(c["records"])==len(poses) for c in camera_data.values())
        visible_ids = {r["id"] for c in camera_data.values() for r in c["records"]
                       if r["status"] in ("VISIBLE_RENDERED", "PARTIALLY_OCCLUDED")}
        statuses = Counter(r["status"] for c in camera_data.values() for r in c["records"])
        result = dict(case=output.name, mesh_sha256=asset.sha256, clearance_variant=getattr(asset,"clearance_variant",False),
                      geometry=poses, lidar=stats, cameras=camera_data, camera_statuses=statuses,
                      lidar_objects=len(stats), rgb_objects=len(visible_ids),
                      seconds=time.perf_counter()-started, lidar_seconds=lidar_s)
    result["memory"] = mem.read()
    audit.write(output/"result.json", result)
    return result


def verify_near_clip():
    a = np.array([[-1., 0., .5], [1., -1., 2.], [1., 1., 2.]])
    tex = np.array([[0., .5], [1., 0.], [1., 1.]])
    result = list(clip_triangle(a, tex))
    assert len(result) == 2 and all((tri[:, 2]>=1).all() for tri, _ in result)
    cross_uv = np.vstack([coords[np.isclose(tri[:, 2],1)] for tri, coords in result])
    assert np.allclose(cross_uv[:, 0], 1/3) and sorted(set(np.round(cross_uv[:, 1], 5))) == [.33333, .66667]
    assert not list(clip_triangle(a-[0, 0, 2], tex))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--asset", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=ROOT/"runs"/"phase2b")
    parser.add_argument("--scene", choices=SCENES, action="append")
    parser.add_argument("--contacts-only", action="store_true")
    parser.add_argument("--multi", action="store_true")
    parser.add_argument("--candidates", type=int, nargs="+")
    args = parser.parse_args()
    sys.path.insert(0, str(args.project))
    import core
    import insert
    import maps

    cv2.setNumThreads(2)
    verify_near_clip()
    args.out.mkdir(parents=True, exist_ok=True)
    start = time.perf_counter()
    if args.contacts_only:
        raw = TruckAsset(args.asset)
        variant = TruckAsset(args.asset, clearance_variant=True)
        audit.write(args.out/"mesh_audit.json", {"source": raw.audit(), "trial": variant.audit()})
        contact_review(raw, variant, args.out)
        print(f"Asset diagnostics finished in {time.perf_counter()-start:.2f}s", flush=True)
        return
    asset = TruckAsset(args.asset, clearance_variant=True)
    ds = core.load_ds(args.project/"data"/"nusc.json")
    saved = audit.read(ROOT/"runs"/"phase2a"/"audit.json")
    for key in args.scene or SCENES:
        row = next(r for r in saved if r["scene"]==key and r["label"]=="truck")
        scene = audit.Scene(core, insert, maps, ds, row["fid"])
        camera_sizes = {}
        for camera, meta in scene.frame["cams"].items():
            with Image.open(meta["path"]) as image:
                camera_sizes[camera] = image.size
        positions, rejected = revalidate(scene, row, asset)
        require(positions, "NO_SAVED_POSES_FIT_ACTUAL_MESH")
        ranked, chosen = select_poses(scene, camera_sizes, positions)
        multi = disjoint(scene, ranked, 3)
        audit.write(args.out/f"{key}_placement.json",
                    dict(scene=key, frame=row["frame"], fid=row["fid"], source_count=len(row["physical_grid"]["valid_poses"]),
                         accepted=positions, counts=dict(accepted=len(positions), rejected=rejected),
                         selected_singles=[p["index"] for p in chosen], disjoint_up_to_three=[p["index"] for p in multi]))
        print(key, "accepted", len(positions), "singles", [p["index"] for p in chosen],
              "disjoint", [p["index"] for p in multi], "rejected", rejected, flush=True)
        if args.candidates:
            lookup = {p["index"]: p for p in positions}
            chosen = [lookup[i] for i in args.candidates]
        if args.multi:
            require(len(multi) >= 3, "THREE_NON_OVERLAPPING_SAVED_MESH_POSES_UNAVAILABLE")
            run_case(scene, asset, multi, args.out/f"{key}_three")
        else:
            for pose in chosen:
                run_case(scene, asset, [pose], args.out/f"{key}_pose_{pose['index']}")


if __name__ == "__main__":
    main()
