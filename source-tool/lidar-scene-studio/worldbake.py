"""worldbake.py — dựng lại một cảnh nuScenes thành thế giới 3D để phát lại trong Studio (nút "Cảnh 3D").

Mỗi cảnh bake một lần, ra thư mục data/worldcache/<bộ>/<cảnh>/:
  ground.jpg   mặt đường nhìn từ trên xuống, ghép từ ảnh của 6 camera ở mọi frame (12 Hz), 5 cm mỗi pixel
  height.bin   độ cao mặt đất (float32, lưới 1 m) để mặt đường lượn theo dốc thật
  points.bin   điểm công trình, cây, cột (float32 x,y,z) gộp từ mọi lượt quét LiDAR (20 Hz)
  colors.bin   màu từng điểm (uint8 r,g,b) lấy từ ảnh camera chụp cùng lúc
  cam/*.jpg    ảnh thu nhỏ của 6 camera để phát đồng bộ
  meta.json    khung toạ độ, quỹ đạo xe mình, track vật thể (kích thước, màu, tư thế theo thời gian), vạch sơn và mép đường
               lấy từ bản đồ HD (nuScenes map expansion) nếu bộ dữ liệu có map_root

Toạ độ: hệ toàn cục của nuScenes trừ đi vị trí xe ở frame đầu, mét, z hướng lên. Thời gian: giây tính từ keyframe đầu.

  python3 -I worldbake.py --ds data/nusc.json --scene scene-0061
  python3 -I worldbake.py --check
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # để chạy được với python3 -I

import argparse
import json
import math
import time

import numpy as np
from PIL import Image
from scipy import ndimage

import maps
from adapters import quat_R
from core import _abs, load_ds, read_pts, read_seg

VERSION = 8            # đổi cách bake thì tăng số này: cảnh đã bake bằng bản cũ sẽ được bake lại
GROUND = (24, 25, 26, 27)   # lidarseg: mặt đường, mặt phẳng khác, vỉa hè, đất cỏ
STATIC = (13, 28, 29, 30)   # lidarseg: giá để xe đạp, công trình, vật tĩnh khác, cây
RES = 0.05             # m mỗi pixel của ảnh mặt đường
HRES = 0.25            # m mỗi ô của lưới độ cao
MARGIN = 40.0          # phần nền giữ lại quanh quỹ đạo xe (m)
REACH = 18.0           # một ảnh chỉ tô mặt đường trong tầm này: xa hơn thì mỗi pixel ảnh trải dài hàng chục cm, nhoè
CAM_H = 1.5            # camera cao hơn mặt đường khoảng này (m); dùng để tính bóng che của vật cản
LIDAR_H = 1.84         # LiDAR cao hơn mặt đường dưới xe (m)
VOX = 0.07             # ô gộp điểm công trình (m): nhỏ hơn thì nhìn gần mịn hơn, file lớn hơn
TONE = 0.4             # ô lấy màu trung vị để khử điểm lạc màu (m)
SUP = 0.5              # điểm của lượt quét không nhãn chỉ được giữ khi nằm trong ô (m) mà keyframe đã xác nhận là vật tĩnh
NAZ, RBIN = 720, 0.25  # lưới cực của phép che khuất: 0,5 độ × 0,25 m
EGO_SIZE = (4.08, 1.73, 1.56)   # Renault Zoe của nuScenes
EGO_AXLE = 1.3         # tâm xe ở trước trục sau khoảng này (m); ego_pose của nuScenes là trục sau


PLACES = {"singapore-onenorth": (1.2996, 103.7876), "singapore-hollandvillage": (1.3112, 103.7961),
          "singapore-queenstown": (1.2942, 103.7861), "boston-seaport": (42.3368, -71.0578)}   # vĩ độ, kinh độ


def sun_dir(ts: float, lat: float, lon: float) -> list[float]:
    """Hướng tới mặt trời (đông, bắc, lên) tại thời điểm Unix ts; sai số cỡ 1 độ, đủ để bóng model đổ cùng phía bóng thật trong ảnh.
    Hệ toàn cục của nuScenes có x hướng đông, y hướng bắc. Thành phần "lên" âm là ban đêm."""
    d = (ts - 946728000) / 86400   # ngày tính từ 2000-01-01 12:00 UTC
    g = math.radians(357.529 + 0.98560028 * d)
    L = math.radians(280.459 + 0.98564736 * d + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g))
    e = math.radians(23.439 - 0.00000036 * d)
    ra, dec = math.atan2(math.cos(e) * math.sin(L), math.cos(L)), math.asin(math.sin(e) * math.sin(L))
    lha = math.radians((18.697374558 + 24.06570982441908 * d) % 24 * 15 + lon) - ra
    la = math.radians(lat)
    el = math.asin(math.sin(la) * math.sin(dec) + math.cos(la) * math.cos(dec) * math.cos(lha))
    az = math.atan2(-math.sin(lha), math.tan(dec) * math.cos(la) - math.sin(la) * math.cos(lha))   # từ bắc, theo chiều kim đồng hồ
    return [round(math.sin(az) * math.cos(el), 4), round(math.cos(az) * math.cos(el), 4), round(math.sin(el), 4)]


def scene_rows(ds: dict, scene: str):
    """Mọi lượt quét LiDAR và mọi ảnh camera của một cảnh (cả keyframe lẫn sweep), kèm tư thế trong hệ toàn cục.

    Trả (frames, lidar, cams): lidar = [{path, ts, R, t, frame?}] với p_toàn_cục = R p + t; cams = {tên: [{path, ts, K, R, t, key}]}
    với p_camera = R p_toàn_cục + t. ds chỉ giữ keyframe, nên sweep đọc thẳng từ bảng nuScenes cạnh thư mục samples/.
    """
    frames = sorted((f for f in ds["frames"].values() if f.get("group") == scene), key=lambda f: f["ts"])
    if not frames:
        raise ValueError(f"không có cảnh {scene} trong bộ dữ liệu")
    if not all("pose" in f and f.get("seg") for f in frames):
        # ponytail: cần lidarseg để tách mặt đất và vật tĩnh; bộ không có thì phải thêm bước tách đất bằng hình học
        raise ValueError("cảnh này thiếu tư thế xe hoặc nhãn lidarseg nên chưa dựng 3D được")
    root = Path(_abs(ds, frames[0]["bin"])).parents[2]
    meta = next((p.parent for p in sorted(root.glob("v1.0-*/sample_data.json"))), None)
    if meta is None:
        raise ValueError(f"không thấy bảng nuScenes (v1.0-*/sample_data.json) trong {root}")
    T = lambda name: json.loads((meta / f"{name}.json").read_text())
    token = next(s["token"] for s in T("scene") if s["name"] == scene)
    samples = {s["token"] for s in T("sample") if s["scene_token"] == token}
    pose, calib = {r["token"]: r for r in T("ego_pose")}, {r["token"]: r for r in T("calibrated_sensor")}
    by_bin = {Path(f["bin"]).name: f for f in frames}
    lidar, cams = [], {}
    for sd in T("sample_data"):
        ch = sd["filename"].split("/")[1]
        if sd["sample_token"] not in samples or not (ch == "LIDAR_TOP" or ch.startswith("CAM_")) or not (root / sd["filename"]).exists():
            continue
        ep, cs = pose[sd["ego_pose_token"]], calib[sd["calibrated_sensor_token"]]
        Re, te, Rs, ts = quat_R(ep["rotation"]), np.array(ep["translation"]), quat_R(cs["rotation"]), np.array(cs["translation"])
        R, t = Re @ Rs, Re @ ts + te   # cảm biến -> toàn cục
        row = {"path": str(root / sd["filename"]), "ts": sd["timestamp"] / 1e6, "key": bool(sd["is_key_frame"])}
        if ch == "LIDAR_TOP":
            lidar.append({**row, "R": R, "t": t, "ego": (te, math.atan2(Re[1, 0], Re[0, 0])), "frame": by_bin.get(Path(sd["filename"]).name)})
        else:
            cams.setdefault(ch, []).append({**row, "K": np.array(cs["camera_intrinsic"]), "R": R.T, "t": -R.T @ t, "pos": t})
    lidar.sort(key=lambda r: r["ts"])
    for rows in cams.values():
        rows.sort(key=lambda r: r["ts"])
    return frames, lidar, cams


def project(P: np.ndarray, cam: dict):
    """Điểm toàn cục N×3 -> (u, v, độ sâu) trên ảnh của camera. Ảnh nuScenes đã khử méo nên chỉ cần mô hình lỗ kim."""
    q = P @ cam["R"].T + cam["t"]
    z = np.where(np.abs(q[:, 2]) < 1e-6, 1e-6, q[:, 2])
    K = cam["K"]
    return K[0, 0] * q[:, 0] / z + K[0, 2], K[1, 1] * q[:, 1] / z + K[1, 2], q[:, 2]


def shadow_map(dxy: np.ndarray, h: np.ndarray, nr: int) -> np.ndarray:
    """Lưới cực [góc, tầm] đánh dấu chỗ mặt đường bị vật cản che khi nhìn từ độ cao camera.

    Vật cản cao h ở tầm r che mặt đường từ r tới r·H/(H − h) (tia từ camera lướt qua đỉnh vật rồi chạm đất).
    Vật cao hơn camera không che mặt đường nào: mọi tia nhìn xuống đất đều đi dưới nó.
    """
    r = np.hypot(dxy[:, 0], dxy[:, 1])
    az = ((np.arctan2(dxy[:, 1], dxy[:, 0]) + math.pi) / (2 * math.pi) * NAZ).astype(int) % NAZ
    r0 = np.minimum((r / RBIN).astype(int), nr)
    r1 = np.minimum((r * CAM_H / np.maximum(CAM_H - h, 0.1) / RBIN).astype(int) + 1, nr)
    diff = np.zeros((NAZ, nr + 2), np.int32)
    for da in (-1, 0, 1):   # nới sang hai ô góc bên cạnh: tia LiDAR thưa hơn pixel ảnh
        np.add.at(diff, ((az + da) % NAZ, r0), 1)
        np.add.at(diff, ((az + da) % NAZ, r1 + 1), -1)
    return np.cumsum(diff, axis=1)[:, :nr + 1] > 0


PAINT = {"DOUBLE_DASHED_WHITE": "dash",   # tên của nuScenes; trên ảnh là vạch đứt đơn chia làn thường gặp
         "SINGLE_SOLID_WHITE": "solid", "DOUBLE_SOLID_WHITE": "double", "SINGLE_SOLID_YELLOW": "yellow",
         "SINGLE_ZIGZAG_WHITE": "solid"}   # ponytail: vạch dích dắc trước chỗ sang đường vẽ thành vạch liền; cần đúng hình thì thêm kiểu "zigzag"


def densify(g: np.ndarray, step: float = 1.0) -> np.ndarray:
    """Đường gấp khúc N×2 thêm điểm để không đoạn nào dài quá step, giữ nguyên các đỉnh: vạch sẽ nằm theo dốc mặt đường."""
    d = np.r_[0.0, np.cumsum(np.hypot(*np.diff(g, axis=0).T))]
    at = np.union1d(np.arange(0.0, d[-1], step), d)
    return np.column_stack([np.interp(at, d, g[:, 0]), np.interp(at, d, g[:, 1])])


def runs(g: np.ndarray, keep: np.ndarray) -> list[np.ndarray]:
    """Cắt đường gấp khúc thành các khúc liền nhau mà mọi đoạn đều được giữ (keep[i] ứng với đoạn g[i] → g[i + 1])."""
    edge = np.flatnonzero(np.diff(np.r_[False, keep, False].astype(np.int8)))
    return [g[a:b + 1] for a, b in zip(edge[::2], edge[1::2])]


def road_paint(root: str, location: str, origin: np.ndarray, lo: np.ndarray, hi: np.ndarray) -> list:
    """Vạch sơn và mép đường của bản đồ HD nằm trong khung [lo, hi] của cảnh: [[kiểu, [[x, y], ...]], ...], toạ độ cảnh, điểm cách ≤ 1 m.

    Kiểu: dash / solid / double / yellow (vạch chia làn theo đúng kiểu sơn bản đồ ghi), double hoặc yellow2 (vạch tim đường),
    edge (mép vùng lái được), bar (một sọc của vạch sang đường). Bản đồ không có độ cao: màn 3D tự đặt vạch lên mặt đường.
    """
    m, o = maps.load(root, location), origin[:2]
    out = []

    def add(kind, g, keep=None):
        g = densify(np.asarray(g, float))
        ok = ((g >= lo + o) & (g <= hi + o)).all(1)
        ok = ok[:-1] & ok[1:]
        for r in runs(g, ok if keep is None else ok & keep(g)):
            out.append([kind, np.round(r - o, 2).tolist()])

    for k, g in m["paint"]:
        add(PAINT.get(k, "solid"), g)
    centre = "yellow2" if location.startswith("boston") else "double"   # bản đồ không ghi kiểu sơn của vạch tim đường: Mỹ vàng đôi, Singapore trắng đôi
    for g in m["marks"]["road_divider"]:
        add(centre, g)

    def kerb(g):   # đoạn là mép đường khi một bên là đường, bên kia không; hai đa giác đường kề nhau thì chỗ giáp không phải mép
        mid, d = (g[:-1] + g[1:]) / 2, np.diff(g, axis=0)
        n = np.column_stack([-d[:, 1], d[:, 0]]) / np.maximum(np.hypot(*d.T), 1e-9)[:, None] * 0.4
        return maps._inside(root, location, "road", mid + n) != maps._inside(root, location, "road", mid - n)

    for ext, holes, pmin, pmax in m["road"]:
        if (pmax >= lo + o).all() and (pmin <= hi + o).all():
            for ring in (ext, *holes):
                add("edge", np.vstack([ring, ring[:1]]), kerb)
    for g in m["marks"]["crossing"]:   # vạch sang đường: các sọc 0,5 m nằm theo chiều ngắn của đa giác, cách nhau 1 m dọc chiều dài
        if (g.max(0) < lo + o).any() or (g.min(0) > hi + o).any():
            continue
        c = g.mean(0)
        u = np.linalg.svd(g - c)[2][0]
        v = np.array([-u[1], u[0]])
        a, b = (g - c) @ u, (g - c) @ v
        for t in np.arange(a.min() + 0.5, a.max() - 0.25, 1.0):
            add("bar", [c + t * u + b.min() * v, c + t * u + b.max() * v])
    return out


def voxel_keys(P: np.ndarray, size: float) -> np.ndarray:
    """Mã ô 3D của từng điểm, gói vào một số int64 (mỗi trục 21 bit: đủ ±100 km ở ô 10 cm)."""
    i = np.floor(P / size).astype(np.int64) + (1 << 20)
    return (i[:, 0] << 42) | (i[:, 1] << 21) | i[:, 2]


def in_boxes(P: np.ndarray, B: np.ndarray, margin: float) -> np.ndarray:
    """Điểm nào nằm trong một hộp bất kỳ. B: M×7 (x, y, z tâm, dài, rộng, cao, yaw)."""
    if not len(B) or not len(P):
        return np.zeros(len(P), bool)
    dx, dy = P[:, None, 0] - B[None, :, 0], P[:, None, 1] - B[None, :, 1]
    c, s = np.cos(B[:, 6])[None], np.sin(B[:, 6])[None]
    u, v = dx * c + dy * s, -dx * s + dy * c
    hit = (np.abs(u) < B[None, :, 3] / 2 + margin) & (np.abs(v) < B[None, :, 4] / 2 + margin) & (np.abs(P[:, None, 2] - B[None, :, 2]) < B[None, :, 5] / 2 + margin)
    return hit.any(1)


def box_corners(b: np.ndarray) -> np.ndarray:
    """8 góc của hộp (x, y, z tâm, dài, rộng, cao, yaw)."""
    c, s = math.cos(b[6]), math.sin(b[6])
    k = np.array([[i, j, k] for i in (-.5, .5) for j in (-.5, .5) for k in (-.5, .5)]) * b[3:6]
    return np.column_stack([b[0] + k[:, 0] * c - k[:, 1] * s, b[1] + k[:, 0] * s + k[:, 1] * c, b[2] + k[:, 2]])


def patch_colour(img: np.ndarray, cam: dict, b: np.ndarray, label: str):
    """Màu của một vật trên một ảnh: trung vị vùng thân (dưới kính với xe, phần áo với người) của hộp chiếu lên ảnh.
    Trả (màu, khoảng cách) hoặc None khi hộp không nằm gọn trong ảnh."""
    u, v, z = project(box_corners(b), cam)
    H, W = img.shape[:2]
    if z.min() < 1.0 or u.min() < 0 or u.max() >= W or v.min() < 0 or v.max() >= H:
        return None
    w, h = u.max() - u.min(), v.max() - v.min()
    top, bottom = (0.2, 0.5) if label.startswith("pedestrian") else (0.45, 0.78)
    u0, u1, v0, v1 = int(u.min() + .3 * w), int(u.max() - .3 * w) + 1, int(v.min() + top * h), int(v.min() + bottom * h) + 1
    px = img[v0:v1, u0:u1].reshape(-1, 3)
    return (np.median(px, axis=0), float(z.mean())) if len(px) >= 4 else None


def bake(ds: dict, scene: str, out: Path, say=print) -> dict:
    t_start = time.time()
    frames, lidar, cams = scene_rows(ds, scene)
    origin = np.array([*lidar[0]["t"][:2], 0.0])
    for r in lidar:
        r["t"] = r["t"] - origin
    for rows in cams.values():
        for c in rows:
            c["t"], c["pos"] = c["t"] + c["R"] @ origin, c["pos"] - origin
    t0 = frames[0]["ts"]
    keys = [r for r in lidar if r["frame"]]

    # ---- lưới của nền: quỹ đạo xe nới ra MARGIN mỗi phía
    path = np.array([r["t"][:2] for r in lidar])
    lo, hi = path.min(0) - MARGIN, path.max(0) + MARGIN
    res = max(RES, float((hi - lo).max()) / 4096)   # ảnh không quá 4096 pixel mỗi cạnh
    nx, ny = (np.ceil((hi - lo) / res)).astype(int)
    hx, hy = (np.ceil((hi - lo) / HRES)).astype(int)
    out.mkdir(parents=True, exist_ok=True)
    (out / "cam").mkdir(exist_ok=True)

    # ---- lượt 0, chỉ keyframe (có lidarseg và hộp): độ cao mặt đất, ô vật tĩnh, track
    say("Đọc keyframe: mặt đất, vật tĩnh, track")
    zsum, zcnt, support, leafy, tracks = np.zeros(hx * hy), np.zeros(hx * hy), [], [], {}
    for r in keys:
        fr = r["frame"]
        G = read_pts(ds, fr)[:, :3].astype(np.float64) @ r["R"].T + r["t"]
        seg = read_seg(ds, fr)
        g = G[np.isin(seg, GROUND)]
        g = g[np.abs(g[:, 2] - (r["t"][2] - LIDAR_H)) < 1.0 + 0.1 * np.hypot(*(g[:, :2] - r["t"][:2]).T)]   # điểm "mặt đất" lệch xa độ cao dưới bánh xe là nhiễu (có điểm sâu -24 m)
        ij = np.floor((g[:, :2] - lo) / HRES).astype(int)
        ok = (ij >= 0).all(1) & (ij[:, 0] < hx) & (ij[:, 1] < hy)
        flat = ij[ok, 1] * hx + ij[ok, 0]
        zsum += np.bincount(flat, g[ok, 2], hx * hy)
        zcnt += np.bincount(flat, minlength=hx * hy)
        support.append(voxel_keys(G[np.isin(seg, STATIC)], SUP))
        leafy.append(voxel_keys(G[seg == 30], SUP))
        for b in fr["boxes"]:
            p = r["R"] @ np.array([b["x"], b["y"], b["z"]]) + r["t"]
            head = r["R"] @ np.array([math.cos(b["yaw"]), math.sin(b["yaw"]), 0.0])
            tr = tracks.setdefault(b.get("inst") or f"{fr['ts']}-{len(tracks)}", {"label": b["label"], "obs": [], "size": [], "col": [], "moving": False})
            tr["obs"].append([fr["ts"], *p, math.atan2(head[1], head[0])])
            tr["size"].append([b["length"], b["width"], b["height"]])
            tr["moving"] |= bool(b.get("moving"))
            tr.setdefault("vis", []).append(b.get("vis", 4))
            # Vật có nhãn đứng trên mặt đất, nên đáy hộp là mẫu độ cao chắc hơn điểm LiDAR quanh đó (dưới gầm xe đỗ không có điểm nào,
            # mượn độ cao của vỉa hè bên cạnh thì xe chìm cả mét): rải mẫu khắp đáy hộp, nặng gấp 30 lần một điểm quét.
            uu, vv = np.meshgrid(np.arange(-b["length"] / 2, b["length"] / 2 + 1e-6, HRES), np.arange(-b["width"] / 2, b["width"] / 2 + 1e-6, HRES))
            side = np.array([-head[1], head[0]]) / max(float(np.hypot(head[0], head[1])), 1e-9)
            foot = p[:2] + uu.reshape(-1, 1) * (head[:2] / max(float(np.hypot(head[0], head[1])), 1e-9)) + vv.reshape(-1, 1) * side
            ij = np.floor((foot - lo) / HRES).astype(int)
            ok = (ij >= 0).all(1) & (ij[:, 0] < hx) & (ij[:, 1] < hy)
            flat = ij[ok, 1] * hx + ij[ok, 0]
            zsum += 30 * (p[2] - b["height"] / 2) * np.bincount(flat, minlength=hx * hy)
            zcnt += 30 * np.bincount(flat, minlength=hx * hy)
    seen = zcnt.reshape(hy, hx) > 0
    Gz = np.where(seen, zsum.reshape(hy, hx) / np.maximum(zcnt.reshape(hy, hx), 1), 0.0)
    near = ndimage.distance_transform_edt(~seen, return_distances=False, return_indices=True)
    Gz = ndimage.gaussian_filter(Gz[near[0], near[1]], 1.0).astype(np.float32)   # ô chưa quét lấy độ cao ô đã quét gần nhất
    height_at = lambda xy: ndimage.map_coordinates(Gz, [(xy[:, 1] - lo[1]) / HRES - .5, (xy[:, 0] - lo[0]) / HRES - .5], order=1, mode="nearest")
    off = np.array([(a << 42) + (b << 21) + c for a in (-1, 0, 1) for b in (-1, 0, 1) for c in (-1, 0, 1)], np.int64)
    support = np.unique((np.unique(np.concatenate(support))[:, None] + off[None]).ravel())   # nới 1 ô mọi phía
    leafy = np.unique(np.concatenate(leafy))   # ô có cây (lidarseg lớp 30)

    for tr in tracks.values():
        o = np.array(tr["obs"])
        o[:, 4] = np.unwrap(o[:, 4])
        tr["obs"], tr["size"] = o, np.median(np.array(tr["size"]), axis=0)

    def boxes_at(ts: float) -> np.ndarray:
        """Hộp của mọi track tại thời điểm ts (nội suy giữa hai keyframe; giữ nguyên 0,3 s trước và sau track)."""
        rows = []
        for tr in tracks.values():
            o = tr["obs"]
            if o[0, 0] - 0.3 <= ts <= o[-1, 0] + 0.3:
                rows.append([*(np.interp(ts, o[:, 0], o[:, k]) for k in (1, 2, 3)), *tr["size"], np.interp(ts, o[:, 0], o[:, 4])])
        return np.array(rows).reshape(-1, 7)

    # ---- lượt 1, mọi lượt quét: bản đồ che khuất + điểm công trình (chưa có màu)
    say(f"Đọc {len(lidar)} lượt quét LiDAR")
    nr = int(REACH / RBIN) + 4
    for r in lidar:
        p = np.fromfile(r["path"], np.float32).reshape(-1, 5)[:, :3]
        G = (p[np.hypot(p[:, 0], p[:, 1]) > 2.2].astype(np.float64) @ r["R"].T + r["t"])   # bỏ điểm trúng chính xe mình
        hag = G[:, 2] - height_at(G[:, :2])
        ob = (hag > 0.3) & (hag < CAM_H - 0.1)
        r["shadow"] = shadow_map(G[ob, :2] - r["t"][:2], hag[ob], nr)
        k = voxel_keys(G, SUP)
        i = np.searchsorted(support, k)
        keep = (hag > 0.12) & (support[np.minimum(i, len(support) - 1)] == k)
        keep[keep] = ~in_boxes(G[keep], boxes_at(r["ts"]), 0.3)
        r["pts"], r["rgb"] = G[keep].astype(np.float32), np.zeros((int(keep.sum()), 3), np.uint8)
        r["got"] = np.zeros(len(r["pts"]), bool)

    # ---- lượt 2, mọi ảnh: tô mặt đường, tô điểm, lấy màu vật thể, ghi ảnh thu nhỏ
    Ztex = ndimage.zoom(Gz, (ny / hy, nx / hx), order=1, mode="nearest", grid_mode=True).astype(np.float32)
    # chỉ tô ô mà LiDAR xác nhận là mặt đất (nới 1,25 m cho kín khe giữa các vòng quét): không tô tường, tán cây xuống nền
    is_ground = ndimage.zoom(ndimage.binary_dilation(seen, iterations=5), (ny / hy, nx / hx), order=0, mode="nearest", grid_mode=True)
    acc, wsum = np.zeros((ny, nx, 3), np.float32), np.zeros((ny, nx), np.float32)
    lts, kts = np.array([r["ts"] for r in lidar]), np.array([r["ts"] for r in keys])
    xs, ys = lo[0] + (np.arange(nx) + .5) * res, lo[1] + (np.arange(ny) + .5) * res
    n_img, done, cam_meta = sum(len(v) for v in cams.values()), 0, {}
    for name, rows in sorted(cams.items()):
        cts = np.array([c["ts"] for c in rows])
        mine = {}   # ảnh thứ i của camera này tô màu cho các lượt quét gần nó nhất về thời gian
        for li, ts in enumerate(lts):
            mine.setdefault(int(np.abs(cts - ts).argmin()), []).append(li)
        cam_meta[name] = []
        for ci, c in enumerate(rows):
            done += 1
            if done % 100 == 0:
                say(f"Ghép ảnh camera {done}/{n_img}")
            im = Image.open(c["path"]).convert("RGB")
            img = np.asarray(im)
            H, W = img.shape[:2]
            im.reduce(5).save(out / "cam" / f"{name}_{ci:04d}.jpg", quality=78)
            cam_meta[name].append([round(c["ts"] - t0, 3), f"cam/{name}_{ci:04d}.jpg"])
            R, t, K, (cx, cy) = c["R"], c["t"], c["K"], c["pos"][:2]

            # mặt đường: mọi ô trong tầm REACH quanh camera, trước ống kính, không bị vật cản che
            i0, i1 = max(0, int((cx - REACH - lo[0]) / res)), min(nx, int((cx + REACH - lo[0]) / res) + 1)
            j0, j1 = max(0, int((cy - REACH - lo[1]) / res)), min(ny, int((cy + REACH - lo[1]) / res) + 1)
            if i1 > i0 and j1 > j0:
                X, Y, Z = xs[None, i0:i1], ys[j0:j1, None], Ztex[j0:j1, i0:i1]
                jj, ii = np.nonzero((R[2, 0] * X + R[2, 1] * Y + R[2, 2] * Z + t[2] > 1.0) & is_ground[j0:j1, i0:i1])
                x, y, z = xs[i0 + ii], ys[j0 + jj], Z[jj, ii]
                d = R[2, 0] * x + R[2, 1] * y + R[2, 2] * z + t[2]
                u = K[0, 0] * (R[0, 0] * x + R[0, 1] * y + R[0, 2] * z + t[0]) / d + K[0, 2]
                v = K[1, 1] * (R[1, 0] * x + R[1, 1] * y + R[1, 2] * z + t[1]) / d + K[1, 2]
                hd = np.hypot(x - cx, y - cy)
                vmax = H - (120 if name == "CAM_BACK" else 3)   # đáy ảnh CAM_BACK là đuôi xe mình
                ok = (u >= 2) & (u < W - 2) & (v >= 2) & (v < vmax) & (hd > 2.5) & (hd < REACH)
                sc = lidar[int(np.abs(lts - c["ts"]).argmin())]
                dx, dy = x - sc["t"][0], y - sc["t"][1]
                a = ((np.arctan2(dy, dx) + math.pi) / (2 * math.pi) * NAZ).astype(int) % NAZ
                ok &= ~sc["shadow"][a, np.minimum((np.hypot(dx, dy) / RBIN).astype(int), nr)]
                w = ((3.0 / hd[ok]) ** 8).astype(np.float32)   # ảnh chụp gần nhất gần như quyết định màu: trộn nhiều ảnh thì nhoè vạch kẻ
                J, I = j0 + jj[ok], i0 + ii[ok]
                acc[J, I] += w[:, None] * img[v[ok].astype(int), u[ok].astype(int)]
                wsum[J, I] += w

            # điểm công trình của các lượt quét cùng lúc với ảnh này
            for li in mine.get(ci, []):
                sc = lidar[li]
                todo = np.flatnonzero(~sc["got"])
                u, v, z = project(sc["pts"][todo].astype(np.float64), c)
                ok = (z > 0.5) & (u >= 0) & (u < W) & (v >= 0) & (v < H)
                sc["rgb"][todo[ok]] = img[v[ok].astype(int), u[ok].astype(int)]
                sc["got"][todo[ok]] = True

            # màu vật thể: chỉ lấy ở ảnh keyframe, lúc hộp nhãn khớp ảnh nhất
            if c["key"] and len(kts):
                kt = kts[np.abs(kts - c["ts"]).argmin()]
                for tr in tracks.values():
                    for o, vis in zip(tr["obs"], tr["vis"]):
                        if o[0] == kt and (got := patch_colour(img, c, np.array([*o[1:4], *tr["size"], o[4]]), tr["label"])):
                            tr["col"].append((vis < 3, got[1], got[0]))   # ưu tiên lần thấy rõ, rồi tới lần ở gần

    # ---- ảnh mặt đường: chỗ chưa ảnh nào thấy thì mượn màu ô gần nhất, càng xa càng ngả về xám trung tính
    say("Ghi ảnh mặt đường và điểm công trình")
    has = wsum > 0
    tex = acc / np.maximum(wsum, 1e-6)[..., None]
    dist, near = ndimage.distance_transform_edt(~has, return_indices=True)
    tex = tex[near[0], near[1]]
    soft = np.stack([ndimage.gaussian_filter(tex[..., k], 12) for k in range(3)], -1)
    grey = np.array([70, 72, 74], np.float32)
    far = np.clip(dist * res / 5.0, 0, 1)[..., None]            # 5 m ngoài vùng đã thấy là xám hẳn
    blur = np.clip(dist * res / 0.5, 0, 1)[..., None]           # lỗ nhỏ giữ nét, lỗ lớn thì làm mờ màu mượn
    tex = (tex * (1 - blur) + soft * blur) * (1 - far) + grey * far
    Image.fromarray(np.clip(tex[::-1], 0, 255).astype(np.uint8)).save(out / "ground.jpg", quality=90)
    gh = Gz[::4, ::4]   # lưới 1 m cho lưới tam giác của mặt đường
    gh.astype("<f4").tofile(out / "height.bin")

    # ---- điểm công trình: gộp theo ô VOX, vị trí và màu là trung bình các lần quét trúng ô
    P = np.concatenate([r["pts"][r["got"]] for r in lidar])
    C = np.concatenate([r["rgb"][r["got"]] for r in lidar]).astype(np.float64)
    _, inv, cnt = np.unique(voxel_keys(P.astype(np.float64), VOX), return_inverse=True, return_counts=True)
    mean = lambda a: np.stack([np.bincount(inv, a[:, k]) / cnt for k in range(3)], 1)
    P, C = mean(P.astype(np.float64)).astype("<f4"), mean(C)
    # Khử điểm lạc màu: tia LiDAR trúng lá, cột mảnh nhưng pixel camera lệch một chút là lấy nhầm màu trời phía sau, nhìn gần thành lấm chấm trắng.
    # Màu chuẩn của mỗi ô TONE là màu của điểm có độ sáng trung vị trong ô. Điểm sáng hơn hẳn thì lấy màu chuẩn; điểm cây thì kéo một nửa về màu chuẩn.
    key, lum = voxel_keys(P.astype(np.float64), TONE), C @ np.array([0.299, 0.587, 0.114])
    order = np.lexsort((lum, key))
    _, start, inv, cnt = np.unique(key[order], return_index=True, return_inverse=True, return_counts=True)
    tone = np.empty_like(C)
    tone[order] = C[order[start + cnt // 2]][inv]
    k = voxel_keys(P.astype(np.float64), SUP)
    tree = (leafy[np.minimum(np.searchsorted(leafy, k), len(leafy) - 1)] == k)[:, None] if len(leafy) else np.zeros((len(P), 1), bool)
    stray = (lum - tone @ np.array([0.299, 0.587, 0.114]) > 45)[:, None]
    C = np.where(stray, tone, np.where(tree, (C + tone) / 2, C))
    # lá: trung bình nhiều lần quét và nhiều pixel làm màu ngả xám; trả lại độ đậm màu (quanh độ sáng của chính điểm đó)
    grey = (C @ np.array([0.299, 0.587, 0.114]))[:, None]
    C = np.clip(np.where(tree, grey + (C - grey) * 1.6, C), 0, 255).astype(np.uint8)
    # Khoảng cách tới điểm lân cận thứ 4: chỗ quét thưa (xa xe, tán cây) thì màn 3D vẽ đốm to hơn cho kín, chỗ dày giữ đốm nhỏ cho nét.
    # Điểm đứng một mình (lân cận thứ 4 xa hơn 0,9 m) là nhiễu lơ lửng: bỏ.
    from scipy.spatial import cKDTree
    gap = cKDTree(P).query(P, k=5, workers=-1)[0][:, 4]
    P, C, gap = P[gap < 0.9], C[gap < 0.9], gap[gap < 0.9]
    C = np.column_stack([C, np.clip(gap * 255, 1, 255).astype(np.uint8)])   # byte thứ 4: khoảng cách đó, 255 = 1 m
    P.tofile(out / "points.bin")
    C.tofile(out / "colors.bin")

    # ---- track: vật đứng yên thì gộp về một tư thế (nhãn từng frame xê dịch vài cm, phát lại sẽ rung)
    out_tracks = []
    for tid, tr in tracks.items():
        o, (l, w, h) = tr["obs"], tr["size"]
        col = sorted(tr["col"], key=lambda c: (c[0], c[1]))[:5]
        rgb = np.median([c[2] for c in col], axis=0) if col else np.array([150, 152, 155])
        still = float(np.ptp(o[:, 1:3], axis=0).max()) < 0.4 and float(np.ptp(o[:, 4])) < 0.2
        st = np.column_stack([o[:, 0] - t0, o[:, 1], o[:, 2], o[:, 3] - h / 2, o[:, 4]])
        if still:
            m = np.median(st, axis=0)
            st = np.array([[st[0, 0], *m[1:]], [st[-1, 0], *m[1:]]])
        out_tracks.append({"id": tid[:8], "label": tr["label"], "size": [round(float(x), 2) for x in (l, w, h)], "still": still,
                           "color": "#%02x%02x%02x" % tuple(int(x) for x in rgb), "states": np.round(st, 3).tolist()})

    ego = [[round(r["ts"] - t0, 3), *np.round(r["ego"][0][:2] - origin[:2] + EGO_AXLE * np.array([math.cos(r["ego"][1]), math.sin(r["ego"][1])]), 3).tolist(),
            round(float(height_at((r["ego"][0][:2] - origin[:2])[None])[0]), 3), round(r["ego"][1], 4)] for r in lidar]
    meta = {"version": VERSION, "scene": scene, "desc": frames[0].get("desc", ""), "location": frames[0].get("location", ""),
            "origin": origin.tolist(), "duration": round(lidar[-1]["ts"] - t0, 3),
            "sun": sun_dir(t0, *PLACES[frames[0]["location"]]) if frames[0].get("location") in PLACES else None,
            "ground": {"x0": float(lo[0]), "y0": float(lo[1]), "w": float(nx * res), "h": float(ny * res), "res": res,
                       "hw": int(gh.shape[1]), "hh": int(gh.shape[0]), "hres": HRES * 4, "seen": round(float(has.mean()), 3)},
            "points": int(len(P)), "ego": {"size": list(EGO_SIZE), "states": ego},
            "paint": road_paint(str(_abs(ds, ds["map_root"])), frames[0]["location"], origin, lo, hi) if ds.get("map_root") and frames[0].get("location") else [],
            # pose: LiDAR của frame → toạ độ cảnh (9 số của R theo hàng, rồi 3 số của t), để vật chèn trong Studio hiện đúng chỗ
            "frames": [{"id": next(k for k, v in ds["frames"].items() if v is f), "t": round(f["ts"] - t0, 3),
                        "pose": [round(float(x), 5) for x in (*r["R"].ravel(), *r["t"])]} for f in frames for r in keys if r["frame"] is f],
            "tracks": out_tracks, "cams": cam_meta, "seconds": round(time.time() - t_start, 1)}
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return meta


def check():
    """Tự kiểm phần hình học: phép chiếu, bóng che, hộp."""
    # vạch gấp khúc 3 m + 4 m: thêm điểm vẫn giữ đỉnh góc, không đoạn nào quá 1 m; bỏ hai đoạn giữa thì còn hai khúc
    g = densify(np.array([[0., 0], [3, 0], [3, 4]]))
    assert len(g) == 8 and [3.0, 0.0] in g.tolist() and np.hypot(*np.diff(g, axis=0).T).max() <= 1.0, g
    assert [len(r) for r in runs(g, np.array([1, 1, 0, 0, 1, 1, 1], bool))] == [3, 4]
    cam = {"R": np.eye(3), "t": np.zeros(3), "K": np.array([[1000., 0, 800], [0, 1000., 450], [0, 0, 1]])}
    u, v, z = project(np.array([[0., 0, 10], [1., 0, 10]]), cam)
    assert (u[0], v[0], z[0]) == (800, 450, 10) and u[1] == 900, "điểm trên trục quang phải rơi vào tâm ảnh"
    # vật cản cao 0,75 m ở tầm 5 m: che mặt đường từ 5 m tới 5·1,5/0,75 = 10 m, không che 4 m và 12 m
    s = shadow_map(np.array([[5.0, 0.0]]), np.array([0.75]), 80)
    a = NAZ // 2
    assert s[a, int(7 / RBIN)] and not s[a, int(4 / RBIN)] and not s[a, int(12 / RBIN)] and not s[(a + NAZ // 4) % NAZ, int(7 / RBIN)]
    B = np.array([[10., 0, 1, 4, 2, 2, math.pi / 2]])   # xe dài 4 m quay ngang: chiếm ±2 m theo y, ±1 m theo x
    assert in_boxes(np.array([[10., 1.8, 1], [11.5, 0, 1]]), B, 0).tolist() == [True, False]
    assert np.allclose(np.ptp(box_corners(B[0]), axis=0), [2, 4, 2])
    e, n, u = sun_dir(1532402927.6, *PLACES["singapore-onenorth"])   # 24/7/2018 11:22 giờ Singapore: mặt trời cao, lệch đông bắc
    assert u > 0.8 and e > 0 and n > 0, (e, n, u)
    assert sun_dir(1532402927.6 + 12 * 3600, *PLACES["singapore-onenorth"])[2] < 0   # 12 giờ sau là đêm
    k = voxel_keys(np.array([[0.05, 0.05, 0.05], [0.06, 0.04, 0.09], [-0.01, 0, 0]]), 0.1)
    assert k[0] == k[1] != k[2]
    print("worldbake: ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ds", type=Path)
    ap.add_argument("--scene")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if a.check:
        check()
    else:
        ds = load_ds(a.ds)
        m = bake(ds, a.scene, a.out or Path(__file__).resolve().parent / "data" / "worldcache" / a.ds.stem / a.scene)
        print(f"{a.scene}: {m['points']} điểm, {len(m['tracks'])} track, mặt đường thấy {m['ground']['seen']:.0%}, {m['seconds']} s")
