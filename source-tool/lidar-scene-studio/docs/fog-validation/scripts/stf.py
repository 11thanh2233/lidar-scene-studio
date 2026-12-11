"""stf.py — đọc Seeing Through Fog (Bijelic et al. 2020): point cloud, nhãn 3D đổi sang toạ độ LiDAR, danh sách frame.

Đường dẫn: STF_DATA (mặc định D:/stf/data, nơi giải nén) và STF_REPO (repo SeeingThroughFog, chứa splits/).
Toạ độ hộp theo tools/DatasetViewer của repo STF: tâm đáy hộp ở camera trái → LiDAR qua cây TF, xoay quanh z một góc −rotz.
"""
from __future__ import annotations

import json
import os
import zlib
from pathlib import Path

import numpy as np

DATA = Path(os.environ.get("STF_DATA", "D:/stf/data"))
REPO = Path(os.environ.get("STF_REPO", Path(__file__).resolve().parents[5] / "SeeingThroughFog-master"))
TF = Path(os.environ.get("STF_TF", DATA.parent / "raw" / "calib_tf_tree_full.json"))
LIDAR = {"hdl64": ("lidar_hdl64_strongest", "lidar_hdl64_s3_roof"), "vlp32": ("lidar_vlp32_strongest", "lidar_vlp32_roof")}
SETS = {"dense": ["dense_fog_day"], "light": ["light_fog_day"], "clear": ["train_clear_day", "val_clear_day", "test_clear_day"],
        "dense_night": ["dense_fog_night"], "light_night": ["light_fog_night"],
        "clear_night": ["train_clear_night", "val_clear_night", "test_clear_night"]}
CARS = {"PassengerCar", "Vehicle", "LargeVehicle", "RidableVehicle"}   # nhóm "xe" trong báo cáo: chỉ dùng PassengerCar
PEDS = {"Pedestrian"}


def quat(q):
    x, y, z, w = (q[k] for k in "xyzw")
    n = np.sqrt(x * x + y * y + z * z + w * w)
    x, y, z, w = x / n, y / n, z / n, w / n
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def _pose(name):
    for t in json.load(open(TF, encoding="utf-8")):
        if t["child_frame_id"] == name:
            m = np.eye(4)
            m[:3, :3] = quat(t["transform"]["rotation"])
            m[:3, 3] = [t["transform"]["translation"][k] for k in "xyz"]
            return m
    raise KeyError(name)


def cam_to_lidar(sensor):
    """Như read.load_calib_data của STF: inv(body→lidar) · body→camera."""
    return np.linalg.inv(_pose(LIDAR[sensor][1])) @ _pose("cam_stereo_left_optical")


def seq(fid: str) -> str:
    return fid.rsplit("_", 1)[0]


def half(fid: str) -> int:
    """0 = nửa khớp, 1 = nửa kiểm tra; chia theo chuỗi ghi (chốt trong 00_TIEU_CHI.md)."""
    return zlib.crc32(seq(fid).encode()) % 2


def frames(cond: str, sensor: str) -> list[str]:
    out = []
    for s in SETS[cond]:
        for line in open(REPO / "splits" / f"{s}.txt", encoding="utf-8"):
            if line.strip():
                fid = line.strip().replace(",", "_")
                if (DATA / LIDAR[sensor][0] / f"{fid}.bin").exists():
                    out.append(fid)
    return sorted(set(out))


def points(fid: str, sensor: str) -> np.ndarray:
    """(N, 4): x, y, z, intensity (0–255). Cột ring bỏ đi."""
    p = np.fromfile(DATA / LIDAR[sensor][0] / f"{fid}.bin", np.float32).reshape(-1, 5)[:, :4]
    return p[np.isfinite(p).all(1)].copy()


def boxes(fid: str, sensor: str, T=None, sign: float = -1.0) -> list[dict]:
    """Hộp nhãn ở toạ độ LiDAR, dạng dict của core.in_box (tâm hộp, yaw). Chỉ lấy vật có cờ visibleLidar."""
    f = DATA / "cam_left_labels_TMP" / f"{fid}.txt"
    if not f.exists():
        return []
    T = cam_to_lidar(sensor) if T is None else T
    out = []
    for line in open(f, encoding="utf-8"):
        k = line.split()
        if len(k) < 26:
            continue
        h, w, l = map(float, k[8:11])
        c = T @ np.array([float(k[11]), float(k[12]), float(k[13]), 1.0])
        out.append({"cls": k[0], "x": c[0], "y": c[1], "z": c[2] + h / 2, "length": l, "width": w, "height": h,
                    "yaw": sign * float(k[17]), "lidar_visible": k[25] == "True"})
    return out
