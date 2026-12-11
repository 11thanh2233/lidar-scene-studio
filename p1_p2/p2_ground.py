"""Local ground support for the P1+P2 clear-weather integration.
Yaw-only cuboids: no independently shifted RGB and no invented tilt.
The plane is an estimate, not a measurement of individual tyre contacts.
"""
from __future__ import annotations
from functools import lru_cache
import json
import math
from pathlib import Path
import struct

import cv2
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial import cKDTree

from camera_composite_step5_v2 import box_R


def require(ok, msg):
    if not ok: raise ValueError(msg)


@lru_cache(maxsize=4)
def raster_paths(metadata):
    with (metadata/'map.json').open(encoding='utf-8') as stream:
        maps = json.load(stream)
    with (metadata/'scene.json').open(encoding='utf-8') as stream:
        scenes = json.load(stream)
    rasters = {log: metadata.parent / row['filename'] for row in maps
               if row['category'] == 'semantic_prior' for log in row['log_tokens']}
    return {scene['name']: rasters.get(scene['log_token']) for scene in scenes}


@lru_cache(maxsize=2)
def read_raster(path):
    # The v1.0 PNGs are large. The semantic prior is only an exclusion check;
    # the target LiDAR controls road support and height at full precision.
    with path.open('rb') as stream:
        header = stream.read(24)
    require(header.startswith(b'\x89PNG\r\n\x1a\n'), 'INVALID_NUSCENES_MAP_PNG')
    width, height = struct.unpack('>II', header[16:24])
    require(width * height <= 1_250_000_000, 'NUSCENES_MAP_SIZE_LIMIT')
    bitmap = cv2.imread(str(path), cv2.IMREAD_REDUCED_GRAYSCALE_4)
    require(bitmap is not None and bitmap.ndim == 2, 'UNREADABLE_NUSCENES_MAP')
    return bitmap, width, height


def frame_raster(core, ds, frame):
    cloud = core._abs(ds, frame['bin'])
    if len(cloud.parents) < 3 or cloud.parent.name != 'LIDAR_TOP':
        return None
    metadata = cloud.parents[2] / 'v1.0-mini'
    if not (metadata/'map.json').is_file() or not (metadata/'scene.json').is_file():
        return None
    path = raster_paths(metadata).get(frame.get('group'))
    if not path or not path.is_file() or not frame.get('pose'):
        return None
    return read_raster(path)


@lru_cache(maxsize=4)
def lane_geometry(map_file):
    with map_file.open(encoding='utf-8') as stream:
        document = json.load(stream)
    nodes = {row['token']: (row['x'],row['y']) for row in document['node']}
    polygons = {row['token']: row for row in document['polygon']}
    rows = []
    for lane in document.get('lane', []) + document.get('lane_connector', []):
        routes = document['arcline_path_3'].get(lane['token'])
        if not routes:
            continue
        polygon = polygons[lane['polygon_token']]
        rim = np.asarray([nodes[token] for token in polygon['exterior_node_tokens']])
        holes = [np.asarray([nodes[token] for token in hole['node_tokens']])
                 for hole in polygon.get('holes', [])]
        rows.append((rim, holes, rim.min(axis=0), rim.max(axis=0), routes))
    return rows


@lru_cache(maxsize=4)
def carpark_geometry(map_file):
    """Car park polygons (global x, y) with the map's row orientation (rad)."""
    with map_file.open(encoding='utf-8') as stream:
        document = json.load(stream)
    nodes = {row['token']: (row['x'],row['y']) for row in document['node']}
    polygons = {row['token']: row for row in document['polygon']}
    rows = []
    for area in document.get('carpark_area', []):
        polygon = polygons[area['polygon_token']]
        rim = np.asarray([nodes[token] for token in polygon['exterior_node_tokens']])
        holes = [np.asarray([nodes[token] for token in hole['node_tokens']]) for hole in polygon.get('holes', [])]
        rows.append((rim, holes, rim.min(axis=0), rim.max(axis=0), float(area['orientation'])))
    return rows


def sample_centerline(routes):
    """Sample positions and tangent angles along the map's straight/arc sections."""
    sections = []
    for arc in routes:
        x, y, heading = arc['start_pose']
        for shape, length in zip(arc['shape'], arc['segment_length']):
            count = max(1, math.ceil(length / .65))
            distance = np.linspace(0., length, count+1)
            if shape == 'S' or arc['radius'] <= 0:
                angles = np.full_like(distance, heading)
                x_values = x + distance * math.cos(heading)
                y_values = y + distance * math.sin(heading)
            else:
                curvature = (1 if shape == 'L' else -1) / arc['radius']
                angles = heading + distance * curvature
                x_values = x + (np.sin(angles)-math.sin(heading)) / curvature
                y_values = y + (math.cos(heading)-np.cos(angles)) / curvature
            sections.append(np.column_stack((x_values,y_values,angles)))
            x, y, heading = x_values[-1], y_values[-1], angles[-1]
    return np.vstack(sections)


class LaneHeadings:
    """Resolve the direction of a lane or intersection connector at a target pose."""
    MAX_DEVIATION = math.radians(15)

    def __init__(self, core, ds, frame):
        self.pose = frame.get('pose')
        self.location = frame.get('location')
        self.required = bool(self.pose and self.location)
        self.lanes = []
        self.carparks = []
        self.cache = {}
        if not self.required:
            return

        import maps
        from matplotlib.path import Path as Polygon

        root = (core._abs(ds, ds['map_root']) if ds.get('map_root')
                else Path(__file__).resolve().parent / 'map_expansion')
        map_file = root / 'expansion' / f'{self.location}.json'
        if not map_file.is_file():
            return

        self.rotation = np.asarray(self.pose['R'])
        self.translation = np.asarray(self.pose['t'])
        self.sensor_height = maps.SENSOR_H
        origin = self.translation[:2]
        lo, hi = [], []
        for exterior, holes, minimum, maximum, routes in lane_geometry(map_file):
            if (maximum < origin - 70).any() or (minimum > origin + 70).any():
                continue
            samples = sample_centerline(routes)
            vectors = np.c_[np.cos(samples[:,2]), np.sin(samples[:,2]), np.zeros(len(samples))]
            local_vectors = vectors @ self.rotation
            headings = np.arctan2(local_vectors[:,1],local_vectors[:,0])
            self.lanes.append((Polygon(exterior), [Polygon(hole) for hole in holes],
                               samples[:,:2], headings))
            lo.append(minimum)
            hi.append(maximum)
        self.lo, self.hi = np.asarray(lo), np.asarray(hi)
        # Parked cars: inside a mapped car park (no lane there) a car may stand along
        # or across the park's row orientation. ponytail: no parking-bay geometry.
        for exterior, holes, minimum, maximum, orientation in carpark_geometry(map_file):
            if (maximum < origin - 70).any() or (minimum > origin + 70).any():
                continue
            vector = np.array([math.cos(orientation), math.sin(orientation), 0.]) @ self.rotation
            base = math.atan2(vector[1], vector[0])
            self.carparks.append((Polygon(exterior), [Polygon(hole) for hole in holes],
                                  [base + k*math.pi/2 for k in range(4)]))

    @staticmethod
    def difference(yaw, lane_yaw):
        return (yaw - lane_yaw + math.pi) % (2 * math.pi) - math.pi

    def headings(self, x, y):
        key = (x,y)
        if key not in self.cache:
            headings = []
            if self.lanes or self.carparks:
                xy = (self.rotation @ [x,y,-self.sensor_height] + self.translation)[:2]
            if self.lanes:
                for i in np.flatnonzero(((self.lo <= xy) & (xy <= self.hi)).all(axis=1)):
                    exterior, holes, samples, tangents = self.lanes[i]
                    if exterior.contains_point(xy) and not any(hole.contains_point(xy) for hole in holes):
                        nearest = np.square(samples-xy).sum(axis=1).argmin()
                        headings.append(tangents[nearest])
            if not headings:
                for exterior, holes, rows in self.carparks:
                    if exterior.contains_point(xy) and not any(hole.contains_point(xy) for hole in holes):
                        headings.extend(rows)
            self.cache[key] = headings
        return self.cache[key]

    def closest(self, x, y, yaw):
        return min(self.headings(x,y), key=lambda heading: abs(self.difference(yaw, heading)), default=None)

    def sample_positions(self, dense=False):
        """Supplement the polar search with positions close to mapped lane centers."""
        positions = set()
        if not self.lanes:
            return []
        inverse = np.linalg.inv(self.rotation[:2,:2]).T
        lateral_offsets = (-1., -.5, 0., .5, 1.) if dense else (-.5, 0., .5)
        longitudinal_offsets = (0., .325) if dense else (0.,)
        for _, _, samples, headings in self.lanes:
            # Solve the same horizontal projection used by headings().
            local = (samples - self.translation[:2] + self.sensor_height * self.rotation[:2,2])
            local = local @ inverse
            for (x,y), yaw in zip(local,headings):
                c,s = math.cos(yaw), math.sin(yaw)
                for offset in lateral_offsets:
                    for advance in longitudinal_offsets:
                        positions.add((round(x - offset*s + advance*c, 2),
                                       round(y + offset*c + advance*s, 2)))
        return sorted(positions)


NEIGHBOUR_S = 1.1   # neighbouring keyframes (nuScenes: 2 Hz) within this many seconds add road support


def neighbour_road(core, ds, frame, g, keep=.30):
    """Road returns from nearby keyframes of the same scene, moved into this frame's sensor coordinates.

    Annotated objects of each neighbour are removed first (moving vehicles leave no trail); only
    points near this frame's ground model are kept. ponytail: unannotated movers are not filtered.
    """
    if not frame.get('pose') or frame.get('ts') is None:
        return np.empty((0, 3))
    Rb, tb = np.asarray(frame['pose']['R']), np.asarray(frame['pose']['t'])
    out = []
    for other in ds['frames'].values():
        if (other is frame or other.get('group') != frame.get('group') or not other.get('pose')
                or abs(other.get('ts', 1e18) - frame['ts']) > NEIGHBOUR_S):
            continue
        q = core.read_pts(ds, other)[:, :3].astype(float)
        seg = core.read_seg(ds, other)
        use = np.isin(seg, (24,)) if seg is not None and len(seg) == len(q) else np.ones(len(q), bool)
        for b in other['boxes']:
            use &= ~core.in_box(q, b, .30)
        q = (q[use] @ np.asarray(other['pose']['R']).T + other['pose']['t'] - tb) @ Rb
        q = q[np.linalg.norm(q[:, :2], axis=1) <= 60.]
        out.append(q[np.abs(q[:, 2] - g.z(q[:, 0], q[:, 1])) <= keep])
    return np.vstack(out) if out else np.empty((0, 3))


class GroundContact:
    # Manual placement retries a rejected pose with loose=True (manual_mesh.exact_pose). Every automatic
    # pipeline leaves it False, so their numbers do not change. lim(strict, loose) picks the active limit.
    loose = False
    loose_walk = None

    def lim(self, strict, loose):
        return loose if self.loose else strict

    def __init__(self, core, ds, frame, points, g, use_raster=False):
        p=np.asarray(points)[:,:3].astype(float)
        require(len(p)==len(g.h),'GROUND_POINT_COUNT_MISMATCH')
        finite=np.isfinite(p).all(axis=1)
        use=finite & (np.abs(g.h)<=.30) & (np.linalg.norm(p[:,:2],axis=1)>1.)
        seg=core.read_seg(ds,frame)
        if seg is not None:
            require(len(seg)==len(p),'GROUND_SEG_COUNT_MISMATCH')
            use &= np.isin(seg,(24,26))
        # No points from labeled objects can support the road plane.
        ids=np.flatnonzero(use)
        for b in frame['boxes']:
            use[ids[core.in_box(p[ids],b,.10)]]=False
        self.walk_points = p[use] if seg is not None else None
        self.walk_tree = cKDTree(self.walk_points[:, :2]) if self.walk_points is not None else None
        driving = use & (seg == 24) if seg is not None else use
        extra = neighbour_road(core, ds, frame, g)
        self.neighbour_points = len(extra)
        self.neighbour_extra = extra
        self.p = np.vstack([p[driving], extra])
        self.tree = cKDTree(self.p[:, :2])
        self.g = g
        self.pose = frame.get('pose')
        self.road_polygons = None
        self.walk_polygons = []
        self.road_screen = None
        self.raster = None
        exact_map = getattr(g, 'exact', None)
        self.map_basis = 'NUSCENES_DRIVABLE_POLYGON' if exact_map is not None else 'UNAVAILABLE'
        if use_raster and exact_map is None and self.pose:
            root = core._abs(ds, ds['map_root']) if ds.get('map_root') else Path(__file__).resolve().parent / 'map_expansion'
            location = frame.get('location')
            if location and (root/'expansion'/f'{location}.json').is_file():
                import maps
                origin = np.asarray(self.pose['t'][:2])
                self.road_polygons = [row for row in maps.load(str(root), location)['road']
                                      if (row[3] >= origin-70).all() and (row[2] <= origin+70).all()]
                self.walk_polygons = [row for row in maps.load(str(root), location)['walk']
                                      if (row[3] >= origin-70).all() and (row[2] <= origin+70).all()]
                self.road_origin = origin-72.
                self.road_screen = np.zeros((721,721), np.uint8)
                for exterior, holes, *_ in self.road_polygons:
                    raster = np.zeros_like(self.road_screen)
                    ring = np.rint((exterior-self.road_origin)*5).astype(np.int32)
                    cv2.fillPoly(raster, [ring], 1)
                    for hole in holes:
                        ring = np.rint((hole-self.road_origin)*5).astype(np.int32)
                        cv2.fillPoly(raster, [ring], 0)
                    self.road_screen |= raster
                # Expand only the inexpensive screening mask by one pixel.
                # Exact polygon containment decides whether P1 may commit.
                self.road_screen = cv2.dilate(self.road_screen, np.ones((3,3), np.uint8))
                self.map_basis = 'NUSCENES_DRIVABLE_POLYGON'
            else:
                self.raster = frame_raster(core, ds, frame)
                if self.raster is not None:
                    self.map_basis = 'NUSCENES_RASTER_ROAD_AND_SIDEWALK_EXCLUSION'
        self.basis='LIDARSEG_DRIVABLE_SURFACE' if seg is not None else 'P1_GROUND_NEAR_RETURNS_NO_SEMANTIC_LABEL'

    def ground_returns(self, label):
        if label == 'pedestrian' and self.walk_tree is not None:
            if self.loose:  # also count road returns of neighbouring frames, as vehicles already do
                if self.loose_walk is None:
                    both = np.vstack([self.walk_points, self.neighbour_extra])
                    self.loose_walk = both, cKDTree(both[:, :2])
                return self.loose_walk
            return self.walk_points, self.walk_tree
        return self.p, self.tree

    def surface(self, b):
        center=np.array([b['x'],b['y']],float)
        # A small neighbourhood; don't fit a global plane over the entire frame.
        radius=float(np.hypot(b['length'],b['width'])/2+2.5)
        points, tree = self.ground_returns(b.get('label'))
        ids=tree.query_ball_point(center,radius)
        least = self.lim(12, 6)
        require(len(ids)>=least,'GROUND_TOO_FEW_ROAD_RETURNS')
        p=points[ids]; X=np.c_[p[:,:2]-center,np.ones(len(p))]
        # Deterministic robust refit. Outlier rejection cannot create support.
        keep=np.ones(len(p),bool)
        for _ in range(3):
            require(int(keep.sum())>=least,'GROUND_TOO_FEW_INLIERS')
            coef,_,rank,_=np.linalg.lstsq(X[keep],p[keep,2],rcond=None)
            require(rank==3 and np.isfinite(coef).all(),'GROUND_DEGENERATE_PLANE')
            res=p[:,2]-X@coef
            keep=np.abs(res)<=.12
        require(int(keep.sum())>=least and keep.mean()>=self.lim(.65, .5),'GROUND_INSUFFICIENT_INLIERS')
        coef,_,rank,_=np.linalg.lstsq(X[keep],p[keep,2],rcond=None)
        err=np.abs(p[keep,2]-X[keep]@coef); p80=float(np.percentile(err,80))
        require(rank==3 and p80<=self.lim(.08, .15) and np.linalg.norm(coef[:2])<=self.lim(.10, .15),'GROUND_UNRELIABLE_LOCAL_PLANE')
        return coef, p[keep, :2], p80

    def global_footprint(self, box):
        import maps
        c, s = np.cos(box['yaw']), np.sin(box['yaw'])
        rotation = np.array([[c,s],[-s,c]])
        extent = np.array([(x,y) for x in np.linspace(-.5,.5,5) for y in np.linspace(-.5,.5,5)])
        points = (extent * [box['length'],box['width']]) @ rotation + [box['x'],box['y']]
        return maps.to_global(self.pose, points)

    def exact_road(self, box):
        if self.road_polygons is None:
            return True
        import maps
        polygons = self.road_polygons
        if box.get('label')=='pedestrian':
            polygons = polygons + self.walk_polygons
        return bool(maps._inside(polygons, self.global_footprint(box)).all())

    def plan(self,b,d,max_dz,contacts=()):
        center=np.array([b['x'],b['y']],float)
        bottom=float(b['z']-b['height']/2)
        original_dz=float(self.g.z(*center)-d['gz'])
        require(abs(original_dz)<=max_dz,'GROUND_ORIGINAL_P1_DZ_LIMIT')
        c,s=np.cos(b['yaw']),np.sin(b['yaw']); R=np.array([[c,s],[-s,c]])
        local=np.array([(x*b['length']/2,y*b['width']/2) for x in (-1,0,1) for y in (-1,0,1)])
        samples=center+local@R
        if self.road_screen is not None and b.get('label')!='pedestrian':
            grid = np.rint((self.global_footprint(b)-self.road_origin)*5).astype(int)
            grid = grid[(grid >= 0).all(axis=1) & (grid < self.road_screen.shape[0]).all(axis=1)]
            require(len(grid)==25 and self.road_screen[grid[:,1],grid[:,0]].all(),
                    'GROUND_OUTSIDE_DRIVABLE_POLYGON')
        elif self.raster is not None:
            bitmap, native_w, native_h = self.raster
            globe = np.c_[samples, np.zeros(len(samples))] @ np.asarray(self.pose['R']).T + self.pose['t']
            px = np.rint(globe[:, 0] * 10 * bitmap.shape[1] / native_w).astype(int)
            py = np.rint((native_h-globe[:, 1]*10) * bitmap.shape[0] / native_h).astype(int)
            inside = (px >= 0) & (px < bitmap.shape[1]) & (py >= 0) & (py < bitmap.shape[0])
            require(inside.all() and (bitmap[py, px] >= 128).all(), 'GROUND_OUTSIDE_NUSCENES_SEMANTIC_PRIOR')
        coef, inliers, p80 = self.surface(b)
        # Every sample must be reasonably close to an actual supporting return.
        support=cKDTree(inliers); dist,_=support.query(samples)
        require(float(dist.max())<=self.lim(2.5, 4.),'GROUND_FOOTPRINT_UNSUPPORTED')
        # Avoid plane extrapolation across empty road/sidewalk. The original
        # P1 on_road gate is retained; additionally compare to its height grid.
        heights=np.c_[samples-center,np.ones(len(samples))]@coef
        grid=np.asarray(self.g.z(samples[:,0],samples[:,1]))
        require(float(np.max(np.abs(heights-grid)))<=self.lim(.25, .40),'GROUND_PLANE_GRID_DISAGREE')
        # Level road: keep the flat, yaw-only cuboid exactly as before. Sloped road:
        # tilt the cuboid (pitch/roll) onto the fitted road plane instead of rejecting;
        # surface() already caps the plane gradient at 10% (~5.7 deg).
        def contact_offsets(t):
            rel = np.c_[[row['xy_local_m'] for row in contacts], [row['z_relative_to_box_m'] for row in contacts]]
            rel = rel @ box_R(dict(b, pitch=t[0], roll=t[1]) if t else b).T
            return rel[:, :2] @ coef[:2] + coef[2] - (b['z'] + rel[:, 2])

        desired = float(heights.max()+.02)
        tilt = None
        if float((desired-heights).max()) > .15 or (contacts and float(np.ptp(contact_offsets(None))) > .08):
            along, across = c*coef[0]+s*coef[1], -s*coef[0]+c*coef[1]
            tilt = (-math.atan(along), math.atan(across))
            desired = float(coef[2]+.02)
            if contacts:
                # Source contacts lie on the donor's own (possibly sloped) road: pick the pitch/roll
                # that puts every wheel on the target plane, pulled weakly toward the road tilt.
                spread = lambda t: np.r_[contact_offsets(tuple(t)) - contact_offsets(tuple(t)).mean(), .1*(t-tilt)]
                tilt = tuple(float(x) for x in least_squares(spread, tilt, bounds=([-.15]*2, [.15]*2)).x)
        dz = desired-bottom

        # Look for a kerb or raised pavement supported by actual nearby
        # returns within the footprint. Do not extrapolate through a step.
        points, tree = self.ground_returns(b.get('label'))
        nearby = points[tree.query_ball_point(center, float(np.hypot(b['length'],b['width'])/2 + .15))]
        relative = (nearby[:, :2]-center) @ R.T
        under = np.all(np.abs(relative) <= np.array([b['length'],b['width']])/2+.08, axis=1)
        residual = nearby[under, 2] - (nearby[under, :2]-center) @ coef[:2] - coef[2]
        if len(residual) >= 8:
            inset = int((np.abs(residual) <= .07).sum())
            step_up = int((residual >= .10).sum())
            step_down = int((residual <= -.10).sum())
            require(not (inset >= 4 and max(step_up,step_down) >= max(4, .20*len(residual))),
                    'GROUND_CURB_OR_SURFACE_STEP')

        if contacts:
            offsets = contact_offsets(tilt)
            # Material contact, not the annotation box edge, defines the rest
            # height. Allow small box/road overlap from cuboid annotation.
            # Balance front and rear wheel error without a fixed upward bias.
            dz = float((offsets.min() + offsets.max()) / 2)
            tire_gaps = dz-offsets
            require(np.all(np.abs(tire_gaps) <= self.lim(.04, .08)),
                    'GROUND_WHEEL_CONTACT_REQUIRES_TILT')
        floor = np.c_[local, np.full(len(local), -b['height']/2)] @ box_R(dict(b, pitch=tilt[0], roll=tilt[1]) if tilt else b).T
        gaps = b['z']+dz+floor[:, 2]-heights
        require(float(gaps.min()) >= self.lim(-.10, -.15) and float(gaps.max()) <= self.lim(.15, .25),
                'GROUND_CUBOID_FOOTPRINT_CLEARANCE')
        require(abs(dz)<=max_dz,'GROUND_CORRECTED_DZ_LIMIT')
        before=bottom+original_dz-heights
        # Modify only the effective source-ground offset passed to the original
        # fit. Original fit shifts the donor points AND cuboid, then rechecks
        # road, overlap, occupancy and LiDAR occlusion at that exact height.
        adjusted={**d,'gz':float(self.g.z(*center)-dz)}
        q={'basis':self.basis,'map_basis':self.map_basis,
           'plane_relative_center':coef.tolist(),'road_inliers':len(inliers),'plane_p80_m':p80,
           'max_support_distance_m':float(dist.max()),'original_min_gap_m':float(before.min()),'original_max_gap_m':float(before.max()),
           'min_gap_m':float(gaps.min()),'max_gap_m':float(gaps.max()),'dz_correction_m':float(dz-original_dz),'dz_total_m':float(dz),
           'estimated_contact_samples':len(contacts),
           **({'tilt':[float(tilt[0]),float(tilt[1])],'tilt_deg':[round(math.degrees(t),2) for t in tilt]} if tilt else {}),
           'neighbour_road_points':self.neighbour_points,
           'note':'Cuboid baseline and source tire contacts share one rigid P1 vertical transform'}
        return adjusted,q
