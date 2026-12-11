"""Read-only Argoverse 2 Sensor adapter, using native ego coordinates and nanoseconds."""
from functools import lru_cache
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from scipy.spatial.transform import Rotation, Slerp

NS = 1_000_000_000
POSE_GAP_NS = 20_000_000
LIDAR_NAMES = ("up_lidar", "down_lidar")
LIDAR_MAPPING_SOURCE = "https://github.com/argoverse/av2-api/issues/77#issuecomment-1178040867"
RAY_UNVERIFIED = "LASER_NUMBER_TO_SENSOR_MAPPING_NOT_AUTHORITATIVELY_VERIFIED"


def feather(path, columns=None):
    import pyarrow.feather

    table = pyarrow.feather.read_table(path, columns=columns, memory_map=True)
    if any(column.null_count for column in table.columns):
        raise ValueError(f"AV2 Feather contains nulls: {path.name}")
    return table


def rigid(row):
    quat = np.array([row[key] for key in ("qx", "qy", "qz", "qw")])
    xyz = np.array([row[key] for key in ("tx_m", "ty_m", "tz_m")])
    # scipy normalizes the quaternion. Some distributed extrinsics are rounded.
    if not np.isfinite(np.r_[quat, xyz]).all() or abs(np.linalg.norm(quat) - 1) > 1e-3:
        raise ValueError("Invalid AV2 rigid transform")
    T = np.eye(4)
    T[:3, :3] = Rotation.from_quat(quat).as_matrix()
    T[:3, 3] = xyz
    return T


def transform(points, matrix):
    return np.asarray(points) @ matrix[:3, :3].T + matrix[:3, 3]


class Av2Log:
    def __init__(self, path):
        self.path = path
        self.sweeps = {int(p.stem): p for p in sorted((path / "sensors" / "lidar").glob("*.feather"))}
        self.images = {c.name: {int(p.stem): p for p in c.glob("*.jpg")}
                       for c in sorted((path / "sensors" / "cameras").iterdir()) if c.is_dir()}
        self.image_times = {name: np.array(sorted(images), dtype=np.int64) for name, images in self.images.items()}
        cal = path / "calibration"
        self.intrinsics = {r["sensor_name"]: r for r in feather(cal / "intrinsics.feather").to_pylist()}
        self.extrinsics = {r["sensor_name"]: rigid(r) for r in feather(cal / "egovehicle_SE3_sensor.feather").to_pylist()}
        if set(self.images) != set(self.intrinsics) or not set(self.images).union(LIDAR_NAMES) <= self.extrinsics.keys():
            raise ValueError("AV2 sensor directories and calibration disagree")
        poses = feather(path / "city_SE3_egovehicle.feather")
        self.times = poses["timestamp_ns"].to_numpy()
        if self.times.dtype != np.int64 or len(self.times) < 2 or np.any(np.diff(self.times) <= 0):
            raise ValueError("AV2 poses require strictly increasing int64 nanoseconds")
        relative = (self.times - self.times[0]).astype(np.float64) / NS
        self.rotations = Rotation.from_quat(np.column_stack([poses[k].to_numpy() for k in ("qx","qy","qz","qw")]))
        self.translations = np.column_stack([poses[k].to_numpy() for k in ("tx_m","ty_m","tz_m")])
        self.slerp = Slerp(relative, self.rotations)
        self.boxes = {}
        for row in feather(path / "annotations.feather").to_pylist():
            dims = [row[k] for k in ("length_m", "width_m", "height_m")]
            matrix = rigid(row)
            if not np.isfinite(dims).all() or min(dims) <= 0:
                raise ValueError("Invalid AV2 cuboid dimensions")
            self.boxes.setdefault(row["timestamp_ns"], []).append({
                "id": row["track_uuid"], "label": row["category"], "ego_from_box": matrix,
                "dimensions_m": dims, "point_count": row["num_interior_pts"]})
        maps = sorted((path / "map").glob("log_map_archive*.json"))
        self.map_path = maps[0] if maps else None

    def pose(self, time):
        t = np.asarray(time, dtype=np.int64)
        hi = np.searchsorted(self.times, t)
        safe_hi = np.minimum(hi, len(self.times)-1)
        lo = np.maximum(hi-1, 0)
        exact = self.times[safe_hi] == t
        gap = self.times[safe_hi] - self.times[lo]
        if np.any((t < self.times[0]) | (t > self.times[-1]) | (~exact & (gap > POSE_GAP_NS))):
            raise ValueError("AV2 pose missing or interpolation gap exceeds 20 ms")
        alpha = (t - self.times[lo]) / np.maximum(gap, 1)
        xyz = self.translations[lo] + alpha[...,None]*(self.translations[safe_hi] - self.translations[lo])
        rot = self.slerp((t-self.times[0]).astype(np.float64)/NS).as_matrix()
        out = np.broadcast_to(np.eye(4), t.shape + (4,4)).copy()
        out[..., :3, :3] = rot
        out[..., :3, 3] = xyz
        return out

    def camera_timestamp(self, name, sweep, *, max_delta_ns=None):
        times = self.image_times[name]
        index = int(np.searchsorted(times, sweep))
        candidates = times[max(0,index-1):min(len(times),index+1)]
        if not len(candidates):
            raise ValueError(f"No image for {name}")
        stamp = int(candidates[np.argmin(np.abs(candidates-sweep))])
        # The historical offline audit used a 50 ms stereo window. Studio
        # passes the current DevKit bound explicitly for both camera types.
        limit = max_delta_ns if max_delta_ns is not None else (
            50_000_000 if name.startswith("stereo_") else 25_000_000)
        if abs(stamp-sweep) > limit:
            raise ValueError(f"{name}: nearest image beyond synchronization bound")
        return stamp

    def camera(self, name, sweep, *, max_delta_ns=None):
        stamp = self.camera_timestamp(name, sweep, max_delta_ns=max_delta_ns)
        path = self.images[name][stamp]
        row = self.intrinsics[name]
        K = np.array([[row["fx_px"],0,row["cx_px"]],[0,row["fy_px"],row["cy_px"]],[0,0,1.]])
        if not np.isfinite(K).all() or min(K[0,0],K[1,1]) <= 0:
            raise ValueError(f"Invalid intrinsics for {name}")
        with Image.open(path) as image:
            width,height = image.size
        if (width,height) != (row["width_px"],row["height_px"]):
            raise ValueError(f"{name}: JPEG and calibration dimensions disagree")
        world = self.pose(stamp) @ self.extrinsics[name]
        relative = np.linalg.inv(world) @ self.pose(sweep)
        return dict(name=name, path=path, timestamp=stamp, timestamp_hz=NS, world=world, K=K,
                    R=relative[:3,:3], t=relative[:3,3], width=width, height=height,
                    delta_ns=stamp-sweep, ego_from_camera=self.extrinsics[name])

    def lidar(self, sweep):
        t = feather(self.sweeps[sweep], ["x","y","z","intensity","laser_number","offset_ns"])
        xyz = np.column_stack([t[k].to_numpy() for k in ("x","y","z")]).astype(np.float32)
        laser = t["laser_number"].to_numpy()
        offsets = t["offset_ns"].to_numpy().astype(np.int64)
        if (laser.dtype.kind not in "iu" or t["offset_ns"].to_numpy().dtype.kind not in "iu"
                or not np.isfinite(xyz).all() or np.any((laser<0)|(laser>63)|(offsets<0))):
            raise ValueError("Invalid AV2 LiDAR XYZ, laser_number or offset_ns")
        cloud = np.column_stack((xyz,t["intensity"].to_numpy(),laser)).astype(np.float32)
        return cloud, np.int64(sweep)+offsets

    def ray_geometry(self, sweep, cloud, acquisition_ns, *, diagnostic_mapping=LIDAR_NAMES):
        """Use the documented physical head, or explicitly swap it for a test."""
        if set(diagnostic_mapping) != set(LIDAR_NAMES) or len(diagnostic_mapping) != 2:
            raise ValueError("A candidate mapping requires both physical sensor names")
        valid = (acquisition_ns >= self.times[0]) & (acquisition_ns <= self.times[-1])
        hi = np.clip(np.searchsorted(self.times, acquisition_ns), 1, len(self.times)-1)
        valid &= (self.times[hi]-self.times[hi-1] <= POSE_GAP_NS) | (self.times[hi]==acquisition_ns)
        origins = np.full((len(cloud),3), np.nan)
        ego_ref_from_city = np.linalg.inv(self.pose(sweep))
        for group,name in enumerate(diagnostic_mapping):
            select = valid & (cloud[:,4].astype(np.int64)//32 == group)
            if select.any():
                poses = self.pose(acquisition_ns[select])
                city_origins = poses[:,:3,:3] @ self.extrinsics[name][:3,3] + poses[:,:3,3]
                origins[select] = transform(city_origins, ego_ref_from_city)
        vectors = cloud[:,:3] - origins
        distances = np.linalg.norm(vectors, axis=1)
        valid &= np.isfinite(distances) & (distances > 0)
        directions = np.full_like(origins, np.nan)
        directions[valid] = vectors[valid] / distances[valid,None]
        return origins, directions, distances, valid

    @lru_cache(maxsize=6)
    def map_polygons(self):
        if self.map_path is None:
            return []
        map_data = json.loads(self.map_path.read_text(encoding="utf-8"))
        return [np.array([[p[k] for k in ("x","y","z")] for p in row["area_boundary"]])
                for row in map_data.get("drivable_areas", {}).values()]


class Av2Dataset:
    def __init__(self, root):
        self.root = Path(root).resolve()
        val = self.root / "val"
        self.logs = {p.name:p for p in sorted(val.iterdir()) if (p/"calibration").is_dir()}
        if not self.logs:
            raise ValueError("No AV2 logs under val/")

    @lru_cache(maxsize=6)
    def log(self, name):
        return Av2Log(self.logs[name])


def project(points, camera):
    xyz = points @ camera["R"].T + camera["t"]
    with np.errstate(divide="ignore",invalid="ignore"):
        uv = (xyz @ camera["K"].T)[:,:2] / xyz[:,2,None]
    w,h = camera["width"],camera["height"]
    visible = (xyz[:,2]>0)&np.isfinite(uv).all(1)&(uv[:,0]>=0)&(uv[:,0]<w)&(uv[:,1]>=0)&(uv[:,1]<h)
    return uv, xyz[:,2], visible


def independent_project(points, log, name, stamp, sweep):
    city = transform(points, log.pose(sweep))
    ego = log.pose(stamp)
    in_ego = (city-ego[:3,3]) @ ego[:3,:3]
    extrinsic = log.extrinsics[name]
    inverse_rotation = extrinsic[:3,:3].T
    rvec = cv2.Rodrigues(inverse_rotation)[0]
    translation = -inverse_rotation @ extrinsic[:3,3]
    row = log.intrinsics[name]
    K = np.array([[row["fx_px"],0,row["cx_px"]],[0,row["fy_px"],row["cy_px"]],[0,0,1.]])
    uv = cv2.projectPoints(in_ego.astype(np.float64),rvec,translation,K,None)[0][:,0]
    return uv, ((in_ego-extrinsic[:3,3]) @ extrinsic[:3,:3])[:,2]
