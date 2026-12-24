"""adapters.py — đưa dữ liệu gốc về dataset.json dùng chung.

  python adapters.py vf   --data ../../../day13/Data-VF --labels a.json b.json --out data/vf.json
  python adapters.py nusc --root /path/nuscenes --version v1.0-mini --out data/nusc.json
  python adapters.py kitti --root ../../../K5-L2L3-Lab-Day17-.../data/class_pack/kitti --out data/carla_kitti.json
  python adapters.py av2  --root /path/av2/sensor/val --out data/av2.json --bins data/av2_bins   # cần pyarrow
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # để chạy được với python3 -I

import argparse
import json
import math
from pathlib import Path

import numpy as np

from core import save_ds, wrap


def vf(data: Path, label_files: list[Path]) -> dict:
    """Bộ VF của khoá học: frame 's01f16' = sequence 1, file lidar thứ 16 (đếm từ 0), 4 float mỗi điểm."""
    labels = {}
    for f in label_files:  # file sau ghi đè file trước
        labels.update({k: v for k, v in json.loads(Path(f).read_text()).items() if isinstance(v, list)})
    frames = {}
    for fid, boxes in sorted(labels.items()):
        seq, idx = int(fid[1:3]), int(fid[4:6])
        files = sorted((data / f"sequence_{seq:02d}" / "lidar").glob("*.bin"))
        frames[fid] = {"bin": str(files[idx].resolve()), "dim": 4, "group": f"seq{seq:02d}", "source": "real",
                       "boxes": [dict(b, yaw=wrap(b["yaw"])) for b in boxes]}
    return {"name": "vf", "frames": frames}


KITTI_CLASS = {"person": "pedestrian", "pedestrian": "pedestrian", "cyclist": "bicycle", "van": "car"}


def kitti(root: Path) -> dict:
    """Gói KITTI dạng Day17 (CARLA -> KITTI): lidar/*.bin 4 float, meta/*.json có P2, R0_rect, Tr_velo_to_cam, objects.

    Hộp trong meta ở hệ camera (đáy hộp, hướng đầu xe là vector); đổi về hệ LiDAR, z = tâm hộp như nusc().
    """
    frames = {}
    for mf in sorted((root / "meta").glob("*.json")):
        m = json.loads(mf.read_text())
        fid, Tr, R0 = m["frame_id"], np.array(m["Tr_velo_to_cam"]), np.array(m["R0_rect"])
        if not (root / "lidar" / f"{fid}.bin").exists():  # gói có meta thừa, không có point cloud
            continue
        R, t = Tr[:, :3], Tr[:, 3]  # p_cam = R p_velo + t
        ax = R.T @ [0, 0, 1]   # trục nhìn của camera trước, trong hệ LiDAR = hướng tiến của xe
        fwd = ("-" if ax[np.abs(ax[:2]).argmax()] < 0 else "") + "xy"[np.abs(ax[:2]).argmax()]
        boxes = []
        for o in m["objects"]:
            if o["class"].lower() in ("ignore", "dontcare"):
                continue
            h, w, l = o["dimensions_hwl"]
            p = R.T @ (np.array(o["bottom_center_camera"]) - t)
            head = R.T @ np.array(o["heading_camera"])
            boxes.append({"x": float(p[0]), "y": float(p[1]), "z": float(p[2] + h / 2), "length": l, "width": w, "height": h,
                          "yaw": wrap(math.atan2(head[1], head[0])), "label": KITTI_CLASS.get(o["class"].lower(), o["class"].lower())})
        # ponytail: source "real" = quét gốc chưa chèn (insert.py chỉ lấy frame "real"); nguồn CARLA ghi ở tên bộ dữ liệu.
        # group = từng frame: insert_one bỏ vật nguồn cùng group với scene đích, gói chỉ có một chuỗi thì chung group
        # sẽ không còn vật nguồn nào (toàn no_donor). Gói không có pose nên vốn chỉ dựng cảnh 1 frame.
        fr = {"bin": str((root / "lidar" / f"{fid}.bin").resolve()), "dim": 4, "group": fid, "source": "real", "boxes": boxes}
        img = root / "rgb" / f"{fid}.png"
        if img.exists():
            fr["cams"] = {"CAM_FRONT": {"path": str(img.resolve()), "K": np.array(m["P2"])[:, :3].tolist(),
                                        "R": (R0 @ R).tolist(), "t": (R0 @ t).tolist()}}
        frames[fid] = fr
    return {"name": f"kitti-{root.parent.name}", **({"forward": fwd} if frames else {}), "frames": frames}


# nuScenes: 23 lớp gốc -> 10 lớp detection
NUSC_CLASS = {"vehicle.car": "car", "vehicle.truck": "truck", "vehicle.bus": "bus", "vehicle.trailer": "trailer",
              "vehicle.construction": "construction_vehicle", "vehicle.motorcycle": "motorcycle",
              "vehicle.bicycle": "bicycle", "human.pedestrian": "pedestrian",
              "movable_object.trafficcone": "traffic_cone", "movable_object.barrier": "barrier"}


# Lớp hiếm, chỉ bật bằng --extra (bộ dữ liệu riêng cho tình huống hiếm; nusc.json giữ 10 lớp để số liệu README không đổi).
# Khoá dài đứng trước: "human.pedestrian.child" phải khớp trước "human.pedestrian".
NUSC_EXTRA = {"human.pedestrian.child": "pedestrian_child", "movable_object.debris": "debris", "animal": "animal",
              "vehicle.emergency": "emergency_vehicle", "movable_object.pushable_pullable": "pushable"}


def quat_R(q) -> np.ndarray:
    """Quaternion (w, x, y, z) của nuScenes -> ma trận xoay 3×3."""
    w, x, y, z = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


class DiskIO:
    """Cách nusc() đọc dữ liệu từ đĩa. Bản web truyền vào một đối tượng cùng ba hàm này nhưng đọc từ file người dùng chọn."""

    def __init__(self, root: Path, version: str, blob_root: Path | None):
        self.meta, self.blobs = root / version, blob_root or root

    def table(self, name: str):
        return json.loads((self.meta / f"{name}.json").read_text())

    def exists(self, filename: str) -> bool:
        return (self.blobs / filename).exists()

    def path(self, filename: str) -> str:
        return str((self.blobs / filename).resolve())


def nusc(root: Path | None, version: str, seg_root: Path | None = None, map_root: Path | None = None,
         blob_root: Path | None = None, extra: bool = False, io=None) -> dict:
    """Đọc thẳng các bảng JSON của nuScenes (không cần devkit, tránh xung đột numpy 2.x).

    Hộp lưu ở hệ toàn cục, kích thước (w, l, h): đổi toàn cục -> ego -> cảm biến LIDAR_TOP.
    Chỉ lấy keyframe một sweep. File .bin có 5 float (x, y, z, intensity, ring).
    """
    io = io or DiskIO(root, version, blob_root)
    T = io.table
    by = lambda rows: {r["token"]: r for r in rows}
    sample, pose, calib = by(T("sample")), by(T("ego_pose")), by(T("calibrated_sensor"))
    inst, cat, scene, log = by(T("instance")), by(T("category")), by(T("scene")), by(T("log"))
    attr = {r["token"]: r["name"] for r in T("attribute")}
    classes = {**NUSC_EXTRA, **NUSC_CLASS} if extra else NUSC_CLASS
    anns = {}
    for a in T("sample_annotation"):
        anns.setdefault(a["sample_token"], []).append(a)
    seg_root = seg_root or root  # gói lidarseg có thể giải nén ở thư mục riêng
    seg = {}
    if seg_root is not None and (seg_root / version / "lidarseg.json").exists():
        seg = {r["sample_data_token"]: r["filename"] for r in json.loads((seg_root / version / "lidarseg.json").read_text())}
    frames, rows, cam_rows = {}, T("sample_data"), {}
    for sd in rows:  # ảnh keyframe của 6 camera, nếu có trên đĩa
        if sd["is_key_frame"] and "/CAM_" in sd["filename"] and io.exists(sd["filename"]):
            cam_rows.setdefault(sd["sample_token"], []).append(sd)
    for sd in rows:
        if not sd["is_key_frame"] or "/LIDAR_TOP/" not in sd["filename"]:
            continue
        if not io.exists(sd["filename"]):  # chỉ lấy frame có file point cloud (trainval tải từng gói; web: thư mục người dùng chọn)
            continue
        Re, te = quat_R(pose[sd["ego_pose_token"]]["rotation"]), np.array(pose[sd["ego_pose_token"]]["translation"])
        cs = calib[sd["calibrated_sensor_token"]]
        Rs, ts = quat_R(cs["rotation"]), np.array(cs["translation"])
        M = Rs.T @ Re.T  # toàn cục -> cảm biến (phần xoay)
        boxes = []
        for a in anns.get(sd["sample_token"], []):
            name = cat[inst[a["instance_token"]]["category_token"]]["name"]
            label = next((v for k, v in classes.items() if name.startswith(k)), None)
            if label is None or a["num_lidar_pts"] < 1:
                continue
            p = Rs.T @ (Re.T @ (np.array(a["translation"]) - te) - ts)
            head = M @ quat_R(a["rotation"])[:, 0]  # trục x của hộp = hướng đầu xe
            w, l, h = a["size"]
            boxes.append({"x": float(p[0]), "y": float(p[1]), "z": float(p[2]), "length": l, "width": w, "height": h,
                          "yaw": wrap(math.atan2(head[1], head[0])), "label": label, "ann": a["token"],
                          "inst": a["instance_token"]})  # inst: cùng một vật qua các frame
            if a.get("visibility_token"):  # phần vật lộ ra trên 6 camera: 1 = 0–40%, 2 = 40–60%, 3 = 60–80%, 4 = 80–100%
                boxes[-1]["vis"] = int(a["visibility_token"])
            names = [attr[t] for t in a["attribute_tokens"]]
            if names:  # vehicle.moving / pedestrian.moving / cycle.with_rider; dùng cho bụi nước sau xe
                boxes[-1]["moving"] = any(n.endswith(".moving") for n in names)
        sc = scene[sample[sd["sample_token"]]["scene_token"]]
        fr = {"bin": io.path(sd["filename"]), "dim": 5, "group": sc["name"], "source": "real",
              "desc": sc["description"], "boxes": boxes, "location": log[sc["log_token"]]["location"],
              "ts": sample[sd["sample_token"]]["timestamp"] / 1e6,  # giây; thứ tự và khoảng cách thời gian giữa các frame
              "pose": {"R": (Re @ Rs).tolist(), "t": (Re @ ts + te).tolist()}}  # cảm biến -> toàn cục
        if sd["token"] in seg:
            fr["seg"] = str((seg_root / seg[sd["token"]]).resolve())
        cams = {}
        for c in cam_rows.get(sd["sample_token"], []):
            # LiDAR -> toàn cục (pose lúc quét LiDAR) -> ego lúc chụp ảnh -> camera: p_cam = R p + t. Ảnh nuScenes đã khử méo.
            cc, cp = calib[c["calibrated_sensor_token"]], pose[c["ego_pose_token"]]
            Rcs, A = quat_R(cc["rotation"]), quat_R(cc["rotation"]).T @ quat_R(cp["rotation"]).T
            cams[c["filename"].split("/")[1]] = {
                "path": io.path(c["filename"]), "K": cc["camera_intrinsic"],
                "R": (A @ Re @ Rs).tolist(),
                "t": (A @ (Re @ ts + te - np.array(cp["translation"])) - Rcs.T @ np.array(cc["translation"])).tolist()}
        if cams:
            fr["cams"] = cams
        frames[sd["sample_token"]] = fr
    ds = {"name": f"nuscenes-{version}", "frames": frames}
    if map_root:
        ds["map_root"] = str(map_root.resolve())
    return ds


# Argoverse 2 (bộ sensor): lớp gốc -> lớp chung với nuScenes; lớp khác giữ tên gốc viết thường.
AV2_CLASS = {"REGULAR_VEHICLE": "car", "LARGE_VEHICLE": "truck", "BOX_TRUCK": "truck", "TRUCK": "truck",
             "TRUCK_CAB": "truck", "BUS": "bus", "SCHOOL_BUS": "bus", "ARTICULATED_BUS": "bus",
             "VEHICULAR_TRAILER": "trailer", "PEDESTRIAN": "pedestrian", "OFFICIAL_SIGNALER": "pedestrian",
             "BICYCLE": "bicycle", "BICYCLIST": "bicycle", "MOTORCYCLE": "motorcycle", "MOTORCYCLIST": "motorcycle",
             "CONSTRUCTION_CONE": "traffic_cone", "DOG": "animal", "ANIMAL": "animal", "STROLLER": "pushable"}


def av2(root: Path, bins: Path, limit: int | None = None) -> dict:
    """Argoverse 2 sensor: <log>/sensors/lidar/<ns>.feather (x, y, z, intensity, laser_number) và <log>/annotations.feather.

    Điểm và hộp gốc ở hệ xe (x tiến, gốc ở mặt đất dưới cầu sau). Cả tool coi gốc toạ độ là cảm biến (độ cao mặt đất, góc
    nhìn, che khuất), nên dời gốc về up_lidar theo calibration; trục giữ nguyên nên ghi forward = "x". Mỗi sweep có nhãn đổi sang .bin
    float32 (x, y, z, intensity, ring) trong `bins`, vì core.read_pts đọc .bin. limit: số log đầu (thử nhanh).
    ponytail: viết theo tài liệu định dạng của AV2, mới thử trên dữ liệu giả cùng định dạng, chưa thử trên log thật.
    """
    import pyarrow.feather as feather  # chỉ cần cho bộ này, không thêm vào phụ thuộc chung
    bins.mkdir(parents=True, exist_ok=True)
    frames = {}
    for log in sorted(p for p in root.iterdir() if (p / "annotations.feather").exists())[:limit]:
        ann = feather.read_table(log / "annotations.feather").to_pydict()
        by_ts = {}
        for i, ts in enumerate(ann["timestamp_ns"]):
            by_ts.setdefault(ts, []).append(i)
        pose_f = log / "city_SE3_egovehicle.feather"
        poses = feather.read_table(pose_f).to_pydict() if pose_f.exists() else None
        pose_at = {t: i for i, t in enumerate(poses["timestamp_ns"])} if poses else {}
        cal = feather.read_table(log / "calibration" / "egovehicle_SE3_sensor.feather").to_pydict()
        i = cal["sensor_name"].index("up_lidar")
        org = np.array([cal[k][i] for k in ("tx_m", "ty_m", "tz_m")])   # ponytail: hai LiDAR chồng nhau, coi chung một gốc
        for ts, rows in sorted(by_ts.items()):
            sweep = log / "sensors" / "lidar" / f"{ts}.feather"
            if not sweep.exists():
                continue
            c = feather.read_table(sweep).to_pydict()
            pts = np.column_stack([c["x"], c["y"], c["z"], c["intensity"], c["laser_number"]]).astype(np.float64)
            pts[:, :3] -= org
            fid = f"{log.name}_{ts}"
            pts.astype(np.float32).tofile(bins / f"{fid}.bin")
            boxes = []
            for i in rows:
                w, x, y, z = (ann[k][i] for k in ("qw", "qx", "qy", "qz"))
                boxes.append({"x": ann["tx_m"][i] - org[0], "y": ann["ty_m"][i] - org[1], "z": ann["tz_m"][i] - org[2], "length": ann["length_m"][i],
                              "width": ann["width_m"][i], "height": ann["height_m"][i],
                              "yaw": wrap(math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))),
                              "label": AV2_CLASS.get(ann["category"][i], ann["category"][i].lower()),
                              "inst": ann["track_uuid"][i]})
            fr = {"bin": str((bins / f"{fid}.bin").resolve()), "dim": 5, "group": log.name, "source": "real",
                  "ts": ts / 1e9, "boxes": boxes}
            if ts in pose_at:
                j = pose_at[ts]
                R = quat_R([poses[k][j] for k in ("qw", "qx", "qy", "qz")])
                fr["pose"] = {"R": R.tolist(), "t": (R @ org + [poses[k][j] for k in ("tx_m", "ty_m", "tz_m")]).tolist()}
            frames[fid] = fr
    return {"name": f"av2-{root.name}", "forward": "x", "frames": frames}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("vf")
    a.add_argument("--data", type=Path, required=True)
    a.add_argument("--labels", type=Path, nargs="+", required=True)
    a.add_argument("--out", type=Path, required=True)
    b = sub.add_parser("nusc")
    b.add_argument("--root", type=Path, required=True)
    b.add_argument("--version", default="v1.0-mini")
    b.add_argument("--out", type=Path, required=True)
    b.add_argument("--seg-root", type=Path, help="thư mục giải nén nuScenes-lidarseg nếu khác --root")
    b.add_argument("--map-root", type=Path, help="thư mục giải nén nuScenes map expansion (có expansion/*.json)")
    b.add_argument("--blob-root", type=Path, help="thư mục chứa samples/ nếu tách khỏi bảng metadata (gói trainval)")
    b.add_argument("--extra", action="store_true", help="thêm lớp hiếm: trẻ em, mảnh vỡ, động vật, xe ưu tiên, xe đẩy")
    k = sub.add_parser("kitti")
    k.add_argument("--root", type=Path, required=True, help="thư mục có lidar/, meta/ (và rgb/ nếu có)")
    k.add_argument("--out", type=Path, required=True)
    v = sub.add_parser("av2")
    v.add_argument("--root", type=Path, required=True, help="thư mục một split của AV2 sensor (chứa các thư mục log)")
    v.add_argument("--out", type=Path, required=True)
    v.add_argument("--bins", type=Path, required=True, help="nơi ghi các sweep đã đổi sang .bin")
    v.add_argument("--limit", type=int, help="chỉ lấy N log đầu")
    args = ap.parse_args()
    ds = (vf(args.data, args.labels) if args.cmd == "vf" else kitti(args.root) if args.cmd == "kitti"
          else av2(args.root, args.bins, args.limit) if args.cmd == "av2"
          else nusc(args.root, args.version, args.seg_root, args.map_root, args.blob_root, args.extra))
    save_ds(ds, args.out)
    n = sum(len(f["boxes"]) for f in ds["frames"].values())
    print(f"{args.out}: {len(ds['frames'])} frame, {n} hộp")
