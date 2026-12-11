"""Audit Phase 2A against the local nuScenes Mini snapshot without reading RGB donors."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import sys
import time
import zlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image
from scipy.spatial import cKDTree

import p2_render
from p2_ground import GroundContact, LaneHeadings, sample_centerline


ROOT = Path(__file__).resolve().parent
PHASE1 = ROOT / "runs" / "phase1_multiview"
MAP_ROOT = ROOT / "map_expansion"
NEAR = 1.
GEOM = ("x", "y", "z", "yaw", "length", "width", "height")
PALETTE = {"verified": "#3ed5a0", "wrong_heading": "#ff765c", "unverified": "#ffcd66"}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, value):
    def convert(x):
        return x.item() if isinstance(x, np.generic) else x.tolist()
    path.write_text(json.dumps(value, indent=2, default=convert, allow_nan=False), encoding="utf-8")


def raw_tables(root):
    path = root / "v1.0-mini"
    tables = {name: {row["token"]: row for row in read(path / f"{name}.json")} for name in
              ("sample_data", "ego_pose", "calibrated_sensor", "sample_annotation")}
    return tables


def validate_frames(frame, fid, raw, adapters, lanes):
    samples = {row["filename"].split("/")[1]: row for row in raw["sample_data"].values()
               if row["sample_token"] == fid and row["is_key_frame"]}

    def world(sensor):
        sample = samples[sensor]
        ego = raw["ego_pose"][sample["ego_pose_token"]]
        calib = raw["calibrated_sensor"][sample["calibrated_sensor_token"]]
        re = adapters.quat_R(ego["rotation"])
        return re @ adapters.quat_R(calib["rotation"]), re @ calib["translation"] + ego["translation"]

    rotation, translation = world("LIDAR_TOP")
    camera_errors = {}
    for name, cam in frame["cams"].items():
        rc, tc = world(name)
        error = max(np.abs(rc.T @ rotation - cam["R"]).max(),
                    np.abs(rc.T @ (translation-tc) - cam["t"]).max())
        camera_errors[name] = error
    positions, headings, dimensions = [], [], []
    for box in frame["boxes"]:
        ann = raw["sample_annotation"][box["ann"]]
        p = rotation.T @ (np.asarray(ann["translation"]) - translation)
        v = rotation.T @ adapters.quat_R(ann["rotation"])[:, 0]
        positions.append(np.linalg.norm(p - [box[k] for k in "xyz"]))
        headings.append(abs(LaneHeadings.difference(box["yaw"], math.atan2(v[1], v[0]))))
        dimensions.append(np.max(np.abs(np.asarray(ann["size"]) -
                                        [box[k] for k in ("width", "length", "height")])))
    lane_paths = read(MAP_ROOT / "expansion" / f"{frame['location']}.json")
    local_routes = [routes for routes in lane_paths["arcline_path_3"].values()
                    if any(np.linalg.norm(np.asarray(arc["start_pose"][:2]) - translation[:2]) < 75
                           for arc in routes)]
    end_position, end_heading = [], []
    for routes in local_routes:
        for arc in routes:
            end = sample_centerline([arc])[-1]
            end_position.append(np.linalg.norm(end[:2] - arc["end_pose"][:2]))
            end_heading.append(abs(LaneHeadings.difference(end[2], arc["end_pose"][2])))
    xy_global = np.asarray([row for _, _, samples, _ in lanes.lanes for row in samples])
    inverse = np.linalg.inv(rotation[:2, :2])
    local = (xy_global - translation[:2] + lanes.sensor_height*rotation[:2, 2]) @ inverse.T
    roundtrip = np.c_[local, np.full(len(local), -lanes.sensor_height)] @ rotation.T + translation
    wrap = [(a, b, math.degrees(LaneHeadings.difference(math.radians(a), math.radians(b))))
            for a, b in ((179, -179), (-179, 179), (359, 1), (90, 270))]
    result = dict(
        raw_annotation_count=len(positions), max_annotation_center_error_m=max(positions),
        max_annotation_yaw_error_deg=math.degrees(max(headings)),
        max_annotation_size_error_m=max(dimensions),
        lidar_rotation_error=np.abs(rotation-frame["pose"]["R"]).max(),
        lidar_translation_error_m=np.abs(translation-frame["pose"]["t"]).max(),
        camera_transform_error=camera_errors, sampled_local_arcs=len(end_position),
        max_arcline_end_error_m=max(end_position), max_arcline_heading_error_deg=math.degrees(max(end_heading)),
        map_xy_roundtrip_error_m=np.abs(roundtrip[:, :2] - xy_global).max(), wrap_cases=wrap,
        lidar_roll_deg=math.degrees(math.atan2(rotation[2, 1], rotation[2, 2])),
        lidar_pitch_deg=math.degrees(math.asin(-rotation[2, 0])),
        map_lanes=len(lanes.lanes),
        map_layers={name: {"total": len(lane_paths[name]), "with_arcline": sum(
            bool(lane_paths["arcline_path_3"].get(row["token"])) for row in lane_paths[name])}
            for name in ("lane", "lane_connector")})
    assert max(result["lidar_rotation_error"], result["lidar_translation_error_m"], *camera_errors.values()) < 1e-9
    assert max(positions) < 1e-9 and max(headings) < 1e-9 and max(dimensions) < 1e-9
    assert np.allclose([row[2] for row in wrap], [-2, 2, -2, -180])
    return result


class Scene:
    def __init__(self, core, insert, maps, ds, fid):
        self.core, self.insert, self.maps = core, insert, maps
        self.frame = ds["frames"][fid]
        self.points = core.read_pts(ds, self.frame)
        self.g = core.ground(ds, self.frame, self.points, self.frame["boxes"])
        self.model = GroundContact(core, ds, self.frame, self.points, self.g, use_raster=True)
        self.lanes = LaneHeadings(core, ds, self.frame)
        self.obstacles = insert.obstacles(self.points, self.g)
        self.obstacle_tree = cKDTree(self.obstacles[:, :2])
        self.boxes = self.frame["boxes"] + [core.EGO]
        self.centers = np.asarray([[b["x"], b["y"]] for b in self.boxes])
        self.radii = np.asarray([math.hypot(b["length"], b["width"])/2 for b in self.boxes])
        self.road = self.model.road_polygons
        self.dividers = maps.load(str(core._abs(ds, ds["map_root"]) if ds.get("map_root") else MAP_ROOT), self.frame["location"])["marks"]
        self.lines = np.concatenate([sample for _, _, sample, _ in self.lanes.lanes])
        self.line_tree = cKDTree(self.lines)

    def local_xy(self, world_xy):
        lane = self.lanes
        return ((world_xy - lane.translation[:2] + lane.sensor_height * lane.rotation[:2, 2])
                @ np.linalg.inv(lane.rotation[:2, :2]).T)

    def heading_at_xy(self, world_xy):
        headings = []
        for index in np.flatnonzero(((self.lanes.lo <= world_xy)
                                     & (world_xy <= self.lanes.hi)).all(axis=1)):
            polygon, holes, samples, tangents = self.lanes.lanes[index]
            if polygon.contains_point(world_xy) and not any(hole.contains_point(world_xy) for hole in holes):
                headings.append(tangents[np.square(samples - world_xy).sum(axis=1).argmin()])
        return headings

    def lane_evidence(self, box):
        x, y, yaw = (box[k] for k in ("x", "y", "yaw"))
        lane = self.lanes
        headings = lane.headings(x, y)
        best = min((abs(lane.difference(yaw, t)) for t in headings), default=None)
        fixed_xy = self.maps.to_global(self.frame["pose"], np.array([[x, y]]))[0]
        z = self.g.z(x, y)
        actual_xy = (lane.rotation @ [x, y, z] + lane.translation)[:2]
        alternative = self.heading_at_xy(actual_xy)
        independent_fixed = self.heading_at_xy(fixed_xy)
        assert np.allclose(headings, independent_fixed)
        closest_distance, _ = self.line_tree.query(fixed_xy)
        rim = self.core.corners(box)
        probes = np.vstack([rim, (rim + np.roll(rim, 1, axis=0))/2, [[x, y]]])
        footprint = [self.lanes.headings(a, b) for a, b in probes]
        return dict(status="unverified" if best is None else "verified" if best <= lane.MAX_DEVIATION + 1e-8
                    else "wrong_heading",
                    headings_deg=np.degrees(headings), nearest_delta_deg=None if best is None else math.degrees(best),
                    nearest_centerline_m=closest_distance,
                    footprint_with_lane=sum(bool(row) for row in footprint),
                    footprint_with_compatible_lane=sum(any(abs(lane.difference(yaw, t)) <= lane.MAX_DEVIATION
                                                            for t in row) for row in footprint),
                    global_xy=fixed_xy, actual_ground_xy=actual_xy,
                    fixed_height_shift_m=np.linalg.norm(fixed_xy - actual_xy),
                    actual_height_headings_deg=np.degrees(alternative))

    def occupied(self, box):
        footprint = self.core.footprint_box(box)
        radius = math.hypot(footprint["length"]/2+.35, footprint["width"]/2+.35)
        ids = self.obstacle_tree.query_ball_point([box["x"], box["y"]], radius)
        return int(self.core.in_box(self.obstacles[ids], box, .2).sum())

    def collisions(self, box):
        r = math.hypot(box["length"], box["width"])/2
        gap = self.model.lim(self.insert.GAP, self.insert.LOOSE_GAP)
        possible = np.flatnonzero(np.linalg.norm(self.centers - [box["x"], box["y"]], axis=1)
                                  <= self.radii + r + math.sqrt(2)*gap)
        return [int(i) for i in possible if self.core.bev_overlap(box, self.boxes[i], gap)]

    def ground(self, box):
        gz = self.g.z(box["x"], box["y"])
        try:
            _, metrics = self.model.plan(box, {"gz": gz}, self.insert.MAX_DZ)
        except ValueError as exc:
            return None, str(exc)
        return metrics, None

    def camera_clips(self, box):
        rows = []
        for name, cam in self.frame["cams"].items():
            with Image.open(cam["path"]) as image:
                w, h = image.size
            projection = p2_render.projection(box, cam, w, h)
            points = p2_render.m.camera_xyz(p2_render.m.xyz(box), cam)
            rows.append(dict(camera=name, image_size=[w, h], depths_m=points[:, 2], roi=None if projection is None
                             else projection["roi"], complete_corners=bool(projection and projection["corners"] is not None),
                             near_cut_edges=sum((points[a, 2] < NEAR) != (points[b, 2] < NEAR)
                                                for a, b in p2_render.m.EDGES)))
        return rows

    def audit_boxes(self, boxes):
        result = []
        for index, box in enumerate(boxes, 1):
            lane = self.lane_evidence(box)
            occ = self.occupied(box)
            conflicts = self.collisions(box)
            siblings = [j for j, b in enumerate(boxes, 1) if j != index
                        and self.core.bev_overlap(b, box, self.insert.GAP)]
            ground, reason = self.ground(box)
            annotated_road = self.model.exact_road(box)
            p1_road = self.g.on_road(box)
            fixed_ground = (ground is not None and ground["original_min_gap_m"] >= -.10
                            and ground["original_max_gap_m"] <= .15)
            physical = annotated_road and p1_road and not conflicts and not siblings and occ <= self.insert.FREE_K
            result.append(dict(index=index, box=box, lane=lane, occupancy_points=occ, collisions=conflicts,
                               synthetic_conflicts=siblings, exact_map_footprint=annotated_road, p1_road=p1_road,
                               ground=ground, ground_error=reason, fixed_ground_clearance_pass=fixed_ground,
                               fixed_valid=physical and fixed_ground and lane["status"] == "verified",
                               fixed_geometry_only=physical and fixed_ground, camera_depth=self.camera_clips(box)))
        return result


def lane_pose_hypotheses(scene, label="truck"):
    for x,y in scene.lanes.sample_positions():
        if 8 <= math.hypot(x,y) <= 55:
            for yaw in sorted({round(h,5) for h in scene.lanes.headings(x,y)}):
                yield dict(label=label,x=float(x),y=float(y),yaw=yaw)


def physical_grid(scene, label, size):
    """A fixed, donor-free search over mapped lane centers and nearby offsets."""
    # Half-metre offsets, centerline samples ~0.65 m, LiDAR radius 8–55 m.
    positions = scene.lanes.sample_positions()
    stages = Counter()
    reasons = Counter()
    valid = []
    for x, y in positions:
        if not 8 <= math.hypot(x, y) <= 55:
            continue
        stages["distinct_xy"] += 1
        headings = {round(yaw, 5) for yaw in scene.lanes.headings(x, y)}
        stages["xy_with_verified_heading"] += bool(headings)
        for yaw in sorted(headings):
            stages["distinct_xy_yaw"] += 1
            box = dict(label=label, x=x, y=y, yaw=yaw, **size)
            if not scene.g.on_road(box) or not scene.model.exact_road(box):
                reasons["road_or_ground_grid_obstacle"] += 1
                continue
            stages["road_footprint"] += 1
            if scene.collisions(box):
                reasons["ego_or_annotation_overlap"] += 1
                continue
            stages["no_ego_or_annotation_collision"] += 1
            box["z"] = scene.g.z(x, y) + box["height"]/2
            ground, reason = scene.ground(box)
            if reason:
                reasons[reason] += 1
                continue
            stages["ground_pass"] += 1
            box["z"] += ground["dz_total_m"]
            if scene.occupied(box) > scene.insert.FREE_K:
                reasons["measured_obstacle_in_box"] += 1
                continue
            stages["physical_pose_pass"] += 1
            valid.append(box)
    assert sum(reasons.values()) + len(valid) == stages["distinct_xy_yaw"]
    # Supply a repeatable simultaneous lower bound. Many adjacent grid samples
    # are interchangeable and cannot hold two vehicles at the same time.
    trials = [sorted(valid, key=key) for key in (
        lambda b: b["x"], lambda b: -b["x"], lambda b: b["y"], lambda b: -b["y"],
        lambda b: math.hypot(b["x"], b["y"]), lambda b: -math.hypot(b["x"], b["y"]))]
    layouts = []
    for order in trials:
        placed = []
        for box in order:
            if not any(scene.core.bev_overlap(box, other, scene.insert.GAP) for other in placed):
                placed.append(box)
        layouts.append(placed)
    return dict(size=size, stages=stages, exclusive_reasons=reasons, valid_poses=valid,
                disjoint_layout=max(layouts, key=len))


def strict_polar(scene, ds, fid, case):
    """Recreate the saved strict search's seed-42 polar component, once per pose."""
    preflight = case["preflight"]
    rng = np.random.default_rng([case["seed"], zlib.crc32(fid.encode())])
    counts = Counter()
    detail = Counter()
    key_cases = {}
    for donor in sorted(preflight["donor_ids"]):
        source_id, index = donor.rsplit("#", 1)
        source = ds["frames"][source_id]["boxes"][int(index)]
        radius = math.hypot(source["x"], source["y"])
        aspect = source["yaw"] - math.atan2(source["y"], source["x"])
        shift = rng.uniform(0, 2*math.pi/72)
        for factor in (1., .95, 1.05, .90, 1.10):
            for i in range(144):
                angle = float(shift)+2*math.pi*i/144
                x, y = radius*factor*math.cos(angle), radius*factor*math.sin(angle)
                natural = aspect + math.atan2(y, x)
                headings = scene.lanes.headings(x, y)
                counts["polar_donor_poses"] += 1
                if not headings:
                    counts["lane_unverified"] += 1
                    # Map-only center check, independent of the annotated occupancy grid.
                    point = scene.maps.to_global(scene.frame["pose"], np.array([[x, y]]))
                    if scene.maps._inside(scene.road, point)[0]:
                        detail["unverified_center_inside_drivable_area"] += 1
                        probe = dict(source, x=x, y=y, yaw=natural)
                        if scene.model.exact_road(probe):
                            detail["unverified_full_footprint_inside_drivable_area"] += 1
                    else:
                        detail["unverified_center_outside_drivable_area"] += 1
                    continue
                lane_yaw = min(headings, key=lambda t: abs(scene.lanes.difference(natural, t)))
                delta = abs(scene.lanes.difference(natural, lane_yaw))
                if delta <= scene.insert.MAX_SPIN:
                    counts["spin_pass"] += 1
                    continue
                counts["spin_over_15_deg"] += 1
                detail["spin_15_to_45_deg" if delta <= math.pi/4 else
                       "spin_45_to_90_deg" if delta <= math.pi/2 else "spin_90_to_180_deg"] += 1
                probe = dict(source, x=x, y=y, yaw=lane_yaw)
                if not scene.g.on_road(probe) or not scene.model.exact_road(probe) or scene.collisions(probe):
                    continue
                detail["spin_reject_lane_aligned_footprint_clear"] += 1
                probe["z"] = scene.g.z(x, y) + probe["height"]/2
                ground, _ = scene.ground(probe)
                if ground is None:
                    continue
                probe["z"] += ground["dz_total_m"]
                if scene.occupied(probe) > scene.insert.FREE_K:
                    continue
                detail["spin_reject_lane_aligned_physical_pass"] += 1
                if not key_cases:
                    key_cases = dict(donor=donor, natural_yaw_deg=math.degrees(natural) % 360,
                                     required_spin_deg=math.degrees(delta), lane_box=probe, ground=ground)
    assert counts["polar_donor_poses"] == len(preflight["donor_ids"]) * 5 * 144
    assert sum(counts[k] for k in ("lane_unverified", "spin_pass", "spin_over_15_deg")) == counts["polar_donor_poses"]
    return dict(counts=counts, detail=detail, sample=key_cases)


def bev(scene, fixed, tag, out):
    fig, axes = plt.subplots(1, 2, figsize=(16, 8), constrained_layout=True)
    cloud = scene.points[::3]
    radius = min(56., max(24., max((math.hypot(r["box"]["x"], r["box"]["y"])+7 for r in fixed), default=35.)))
    for ax in axes:
        ax.set_facecolor("#131d29")
        # x forward, y left, displayed as forward up and left left.
        ax.scatter(-cloud[:, 1], cloud[:, 0], s=.25, c="#a8bbc9", alpha=.30, linewidths=0)
        ax.scatter([0], [0], c="white", marker="^", s=30)
        for box in scene.frame["boxes"]:
            p = scene.core.corners(box)
            ax.plot(-p[[0, 1, 2, 3, 0], 1], p[[0, 1, 2, 3, 0], 0], color="#b7c5d1", lw=.6, alpha=.65)
        ax.set(xlim=(-radius, radius), ylim=(-radius, radius), aspect="equal",
               xlabel="−y LiDAR (m)", ylabel="x LiDAR (m)")
    for row in fixed:
        b, index = row["box"], row["index"]
        p = scene.core.corners(b)
        for ax, color in zip(axes, ("#77baff", PALETTE[row["lane"]["status"]])):
            ax.plot(-p[[0, 1, 2, 3, 0], 1], p[[0, 1, 2, 3, 0], 0], color=color, lw=2.)
            ax.arrow(-b["y"], b["x"], -2.5*math.sin(b["yaw"]), 2.5*math.cos(b["yaw"]),
                     color=color, width=.085, head_width=.75, length_includes_head=True, zorder=6)
            ax.annotate(str(index), (-b["y"], b["x"]), (3, 4), textcoords="offset points", color=color,
                        fontsize=10, weight="bold", zorder=7)
    ax = axes[1]
    for polygon, holes, _, _ in scene.lanes.lanes:
        for ring in (polygon, *holes):
            p = scene.local_xy(ring.vertices)
            ax.plot(-p[:, 1], p[:, 0], color="#489bbd", alpha=.5, lw=.55)
    for kind in ("road_divider", "lane_divider"):
        for line in scene.dividers[kind]:
            if (np.abs(line - scene.lanes.translation[:2]).max(axis=1) > radius+4).all():
                continue
            p = scene.local_xy(line)
            ax.plot(-p[:, 1], p[:, 0], color="#af96e0", alpha=.72, lw=.6)
    for _, _, pts, yaws in scene.lanes.lanes:
        p = scene.local_xy(pts[::7])
        yaw = yaws[::7]
        ax.quiver(-p[:, 1], p[:, 0], -np.sin(yaw), np.cos(yaw), color="#61d9fa", alpha=.75,
                  width=.0025, scale=18)
    p = scene.model.p[::4]
    ax.scatter(-p[:, 1], p[:, 0], s=1.7, c="#55ad7a", alpha=.50, linewidths=0)
    axes[0].set_title("Trước kiểm tra · hộp P1 và mẫu LiDAR")
    ax.set_title("Sau kiểm tra · làn, chiều lưu thông và điểm đỡ mặt đường")
    fig.suptitle(tag + " · xanh lá: đúng làn · cam: lệch hướng · vàng: chưa xác minh", fontsize=13)
    fig.savefig(out / (tag + "_bev.png"), dpi=155)
    plt.close(fig)


def clip_previews(scene, rows, out, version):
    for row in rows:
        for camera in row["camera_depth"]:
            if not camera["roi"] or camera["complete_corners"]:
                continue
            name = camera["camera"]
            cam = scene.frame["cams"][name]
            rgb = p2_render.rgb(cam["path"])
            record = dict(status="NOT_RENDERED", box=row["box"], roi_xyxy=camera["roi"],
                          index=row["index"], **{"class": row["box"]["label"]})
            # The previous renderer skipped this entire record when any
            # corner crossed the plane. Keep the reference stable on replay.
            overlay = (rgb if version == "before"
                       else p2_render.cuboid_overlay(rgb, [record], cam, include_failed=True))
            unchanged = p2_render.cuboid_overlay(rgb, [record], cam, include_failed=False)
            assert np.array_equal(rgb, unchanged)
            delta = np.any(overlay != rgb, axis=2)
            camera["overlay_changed_pixels"] = int(delta.sum())
            camera["overlay_changed_inside_roi"] = int(delta[camera["roi"][1]:camera["roi"][3],
                                                             camera["roi"][0]:camera["roi"][2]].sum())
            Image.fromarray(overlay).save(out / f"near_{row['index']}_{name}_{version}.jpg", quality=92)


def main_ground_details(scene, boxes):
    """Measure every original footprint, including ones rejected at lane/road."""
    results = []
    for box in boxes:
        center = np.array([box["x"], box["y"]])
        yaw = box["yaw"]
        c, s = math.cos(yaw), math.sin(yaw)
        rotation = np.array([[c, s], [-s, c]])
        extent = np.array([(x, y) for x in np.linspace(-.5, .5, 5) for y in np.linspace(-.5, .5, 5)])
        footprints = (extent * [box["length"], box["width"]]) @ rotation + center
        road = scene.maps._inside(scene.road, scene.maps.to_global(scene.frame["pose"], footprints))
        points, tree = scene.model.ground_returns(box["label"])
        radius = math.hypot(box["length"], box["width"])/2 + 2.5
        ids = tree.query_ball_point(center, radius)
        row = dict(donor=box["donor"], exact_road_samples=int(road.sum()), footprint_samples=len(road),
                   road_return_candidates=len(ids), occupancy_points=scene.occupied(box))
        try:
            plane, inliers, p80 = scene.model.surface(box)
        except ValueError as exc:
            row["surface_error"] = str(exc)
        else:
            p3 = np.array([-plane[0], -plane[1], 1.])
            n_world = np.asarray(scene.frame["pose"]["R"]) @ p3
            heights = (footprints-center) @ plane[:2] + plane[2]
            gaps = box["z"] - box["height"]/2 - heights
            row.update(inliers=len(inliers), p80_m=p80, plane=plane,
                       farthest_footprint_support_m=float(cKDTree(inliers).query(footprints)[0].max()),
                       footprint_height_span_m=float(np.ptp(heights)),
                       fixed_cuboid_gap_min_m=float(gaps.min()), fixed_cuboid_gap_max_m=float(gaps.max()),
                       slope_lidar_deg=math.degrees(math.atan(np.linalg.norm(plane[:2]))),
                       slope_world_deg=math.degrees(math.atan2(np.linalg.norm(n_world[:2]), n_world[2])),
                       relative_longitudinal_grade=float(plane[:2] @ rotation[0]),
                       relative_transverse_grade=float(plane[:2] @ rotation[1]))
        results.append(row)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=ROOT / "runs" / "phase2a")
    parser.add_argument("--overlays-after", action="store_true")
    parser.add_argument("--ground-details", action="store_true")
    args = parser.parse_args()
    sys.path.insert(0, str(args.project))
    import adapters
    import core
    import insert
    import maps

    args.out.mkdir(parents=True, exist_ok=True)
    ds = core.load_ds(args.project / "data" / "nusc.json")
    previous = read(PHASE1 / "baseline.json")
    saved = read(PHASE1 / "after.json")
    snapshot = next(row for row in previous if row["policy"] == "preserve")
    if args.overlays_after:
        scene = Scene(core, insert, maps, ds, snapshot["frame_id"])
        fixed = scene.audit_boxes(snapshot["boxes"])
        clip_previews(scene, fixed, args.out, "after")
        write(args.out / "near_after.json", fixed)
        return
    if args.ground_details:
        scene = Scene(core, insert, maps, ds, snapshot["frame_id"])
        observed = sorted(snapshot["boxes"], key=lambda b: b["length"]*b["width"])
        sizes = [{k: observed[i][k] for k in GEOM[4:]} for i in (0, -1)]
        write(args.out / "ground_details.json", dict(
            boxes=main_ground_details(scene, snapshot["boxes"]),
            sensitivity=[physical_grid(scene, "bus", size) for size in sizes]))
        return
    raw = raw_tables(args.dataset)
    specs = [(row["scene"], row["frame"], row["label"], row["frame_id"]) for row in saved
             if row["k"] == 6 and row["policy"] == "strict" and row["scene"] != "scene-0655"]
    by_scene = {scene: (frame, fid) for scene, frame, _, fid in specs}
    frame, fid = by_scene["scene-0796"]
    specs.append(("scene-0796", frame, "bus", fid))
    banks = {}
    for label in ("bus", "truck"):
        frames = {k: dict(fr, boxes=fr["boxes"]) for k, fr in ds["frames"].items()
                  if any(b["label"] == label for b in fr["boxes"])}
        start = time.perf_counter()
        banks[label] = [d for d in insert.build_bank(dict(ds, frames=frames)) if d["box"]["label"] == label]
        print(label, "standalone donors", len(banks[label]), "seconds", round(time.perf_counter()-start, 2), flush=True)
    results = []
    for name, frame, label, fid in specs:
        start = time.perf_counter()
        case = next((row for row in saved if row["policy"] == "strict" and row["k"] == 6
                     and row["frame_id"] == fid and row["label"] == label), None)
        scene = Scene(core, insert, maps, ds, fid)
        transform = validate_frames(scene.frame, fid, raw, adapters, scene.lanes)
        why = Counter()
        _, all_boxes, _ = insert.insert_one(ds, fid, banks[label], {label: len(banks[label])}, "p1", 6, 42,
                                            why=why, labels=[label])
        boxes = [b for b in all_boxes if b.get("synthetic")]
        if fid == snapshot["frame_id"] and label == "bus":
            assert len(boxes) == len(snapshot["boxes"]) == 6
            for box, old in zip(boxes, snapshot["boxes"]):
                assert all(box[k] == old[k] for k in (*GEOM, "donor", "n_pts"))
        anchor = banks[label]
        dims = np.array([[row["box"][k] for k in GEOM[4:]] for row in anchor])
        idx = np.linalg.norm(dims - np.median(dims, axis=0), axis=1).argmin()
        size = {k: anchor[idx]["box"][k] for k in GEOM[4:]}
        fixed = scene.audit_boxes(boxes)
        grid = physical_grid(scene, label, size)
        polar = strict_polar(scene, ds, fid, case) if case else None
        tag = f"{name}_f{frame}_{label}"
        bev(scene, fixed, tag, args.out)
        if fid == snapshot["frame_id"] and label == "bus":
            clip_previews(scene, fixed, args.out, "before")
        result = dict(scene=name, frame=frame, fid=fid, label=label, seed=42, count=6,
                      standalone_replay_count=len(boxes), standalone_rejections=why,
                      transforms=transform, fixed=fixed, physical_grid=grid, strict_polar=polar,
                      saved_strict_after=case, elapsed_s=round(time.perf_counter()-start, 2))
        results.append(result)
        write(args.out / "audit.json", results)
        print(tag, "P1", len(boxes), "fixed", sum(b["fixed_valid"] for b in fixed),
              "grid", grid["stages"], "disjoint", len(grid["disjoint_layout"]), "seconds", result["elapsed_s"], flush=True)


if __name__ == "__main__":
    main()
