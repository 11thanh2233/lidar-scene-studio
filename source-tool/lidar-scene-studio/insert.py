"""insert.py — TOOL CHÍNH: chèn vật thể LiDAR đã gán nhãn vào scene khác, kèm cuboid.

Hai chế độ để so baseline -> pilot trên cùng scene đích, cùng vật nguồn, cùng seed:
  b0  GT-sampling nguyên bản (SECOND / OpenPCDet): dán ở đúng toạ độ cũ, chỉ loại khi chồng hộp trên BEV.
  p1  Theo khuôn Real3D-Aug: xoay vật quanh trục z của cảm biến (giữ khoảng cách, góc nhìn, mật độ điểm),
      hạ/nâng theo mặt đất của scene đích, bắt nằm trên vùng lái được, chỗ đặt phải trống,
      z-buffer hai chiều (vật bị che + bóng che của vật).

  python insert.py --ds data/vf.json --out out/p1 --mode p1 --k 3 --seed 42
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # để chạy được với python3 -I

import argparse
import json
import math
import time
import zlib
from collections import Counter
from pathlib import Path

import numpy as np

import mesh
from core import (FRAME_KEYS, META_KEYS, MIN_PTS, OBST_H, VERSION, _abs, bev_overlap, box_R, ground, in_box, load_ds,
                  occlude, read_pts, recount, rng_m, save_ds, sha256, wrap, wrong_way)

MIN_VIS = 4      # kho vật: chỉ lấy vật nguồn lộ 80–100% (visibility của nuScenes). Mảnh xe bị che dời ra chỗ trống thì
                 # detector pretrained không còn nhận ra (detcheck.py: ô tô lộ dưới 40% từ 84% xuống 26%)
MAX_DZ = 0.5     # |Δz| tối đa khi đặt lên mặt đất mới: lớn hơn thì góc ngẩng của tia đã đổi đáng kể
GAP = 0.3        # khe hở BEV tối thiểu tới hộp khác (m)
FREE_K = 3       # số điểm vật cản tối đa của scene đích nằm trong hộp (đã nới 0,2 m)
KEEP_FRAC = 0.25 # CA-aug: loại nếu che khuất làm mất > 75% số điểm
TRIES = 20       # số góc thử cho mỗi vật (đặt tay: số vật nguồn thử cho mỗi điểm)
SPREAD_M = 10.0  # --spread: bề rộng một dải khoảng cách (m)
MAX_SPIN = math.radians(15)  # đặt tay có chọn hướng: xoay vật quanh tâm hộp tối đa 15° (mặt nhìn thấy lệch ít)
MAX_DR = 0.1     # đặt tay: dịch dọc tia tối đa 10% khoảng cách (ít nhất 1 m), mật độ điểm lệch không quá ~20%
# Vòng nới của đặt tay: chỉ chạy khi các ngưỡng chặt ở trên không đặt được, nên lượt đặt nào trước đây thành công thì vẫn
# cho đúng kết quả cũ. Không nới các mã chặn của checker (validate.py: E1 chồng hộp, E2 ngoài đường, E4 chỗ có vật cản).
LOOSE_DR = 0.25                  # vật nguồn xa hơn điểm đặt tối đa 25% (ít nhất 2 m): vật thưa hơn thật tới ~36%; gần hơn thì bao nhiêu cũng nhận
LOOSE_SPIN = math.radians(45)    # xoay quanh tâm hộp tối đa 45°
LOOSE_ROUND = 1.2                # vật có cạnh đáy dài nhất < 1,2 m (thùng rác, cọc, thú nhỏ): hướng nào cũng nhận, như người đi bộ
LOOSE_GAP = 0.1                  # khe hở BEV tới hộp khác (m); checker chỉ cấm chồng


def bank_frames(ds: dict, every: int, per_label: int = 100) -> list[str]:
    """Frame để dựng kho thưa: một trong mỗi `every` frame, cộng thêm frame của lớp hiếm để lớp nào cũng còn chừng
    per_label frame (lớp có ít hơn thì lấy hết). Lấy thưa đều theo every thì lớp chỉ có 22 frame còn 2-3 mẫu."""
    ids = list(ds["frames"])
    keep = set(ids[::every])
    by: dict = {}
    for fid in ids:
        for label in {b["label"] for b in ds["frames"][fid]["boxes"]}:
            by.setdefault(label, []).append(fid)
    for fs in by.values():
        if sum(f in keep for f in fs) < per_label:   # lớp phổ biến đã đủ frame từ lượt lấy thưa
            keep.update(fs[::max(1, len(fs) // per_label)])
    return [f for f in ids if f in keep]


SHADOW_CLOSE = 3   # xem fit(): bóng che của vật chèn để lọt điểm giống vật thật


def build_bank(ds: dict, min_pts: int = MIN_PTS, every: int = 1, min_vis: int = MIN_VIS, fids=None) -> list[dict]:
    """Kho vật thể: điểm trong hộp của mọi vật thật có ≥ min_pts điểm và lộ đủ, kèm độ cao mặt đất tại chỗ cũ.
    fids: chỉ lấy các frame này (kho thưa, xem bank_frames); không có thì lấy một trong mỗi `every` frame."""
    bank = []
    for fid in (list(ds["frames"])[::every] if fids is None else fids):
        fr = ds["frames"][fid]
        if fr.get("source", "real") != "real":
            continue
        pts = read_pts(ds, fr)
        g = ground(ds, fr, pts, fr["boxes"], use_map=False)  # kho vật chỉ cần độ cao mặt đất
        for k, b in enumerate(fr["boxes"]):
            # ponytail: bộ không có trường vis (VF, KITTI, zip CVAT) thì không lọc được; khi cần: so số điểm với số tia đi qua hộp
            if b.get("vis", 4) < min_vis:
                continue
            m = in_box(pts, b)
            gz = g.z(b["x"], b["y"])
            gap = b["z"] - b["height"] / 2 - gz
            # kho phải sạch: nhãn nguồn lơ lửng/chìm thì vật chèn cũng lơ lửng/chìm theo
            if m.sum() >= min_pts and -0.15 <= gap <= 0.3:
                bank.append({"id": f"{fid}#{k}", "group": fr.get("group"), "box": b, "pts": pts[m], "gz": gz})
    return bank


def rotate(pts: np.ndarray, b: dict, dth: float):
    """Xoay cả điểm lẫn hộp một góc dth quanh trục z của cảm biến."""
    c, s = math.cos(dth), math.sin(dth)
    p = pts.copy()
    p[:, 0], p[:, 1] = c * pts[:, 0] - s * pts[:, 1], s * pts[:, 0] + c * pts[:, 1]
    return p, dict(b, x=c * b["x"] - s * b["y"], y=s * b["x"] + c * b["y"], yaw=wrap(b["yaw"] + dth))


def place_b0(d, scene, boxes, g, rng, why):
    if any(bev_overlap(d["box"], o) for o in boxes + [g.ego]):
        why["overlap"] += 1
        return None
    return scene[~in_box(scene, d["box"])], d["pts"], dict(d["box"]), {"dth": 0.0, "dz": 0.0}


def fit(d, p, b, scene, boxes, g, obst, why, info, free=False, max_dz=MAX_DZ, contra=False, loose=False):
    """Hạ vật (đã xoay) theo mặt đất scene đích rồi qua các phép kiểm của P1. Trượt phép nào thì trả None.

    free=True (cảnh tai nạn): bỏ luật về vị trí (trên đường, không chồng vật khác, đúng chiều làn, chỗ trống, chênh mặt
    đất). Vẫn giữ phần vật lý của cảm biến: bám mặt đất, che khuất hai chiều, và không đè lên xe mang cảm biến.
    contra=True (xe đi ngược chiều có chủ ý): chỉ bỏ luật chiều làn, mọi luật khác giữ nguyên.
    loose=True (vòng nới của đặt tay): khe hở tới hộp khác còn LOOSE_GAP, và bị che bao nhiêu cũng nhận miễn còn MIN_PTS điểm.
    """
    dz = g.z(b["x"], b["y"]) - d["gz"]  # giữ nguyên khoảng hở đáy–mặt đất của vật nguồn
    if abs(dz) > max_dz and not free:
        why["dz"] += 1
        return None
    p[:, 2] += dz
    b["z"] += dz
    if not free and not g.on_road(b):
        why["off_road"] += 1
        return None
    if any(bev_overlap(b, o, LOOSE_GAP if loose else GAP) for o in ([g.ego] if free else boxes + [g.ego])):
        why["overlap"] += 1
        return None
    if not free and not contra and wrong_way(g, b):
        why["wrong_way"] += 1
        return None
    if not free and in_box(obst, b, 0.2).sum() > FREE_K:
        why["occupied"] += 1
        return None
    rest = scene[~in_box(scene, b)]
    # ô lấp bóng 3×3 thay vì 5×5: vẫn để lọt điểm qua khe giữa hai lượt quét như vật thật. Đo trên nuScenes mini (80 frame):
    # tỉ lệ điểm sau vật (đo bằng occlude chuẩn) của vật chèn trung vị 0,013 / P95 0,25, của vật thật 0,013 / 0,33; 5×5 cho 0 ở 98% vật.
    keep_s, keep_o = occlude(rest, p, close=SHADOW_CLOSE)
    if keep_o.sum() < (MIN_PTS if free or loose else max(MIN_PTS, KEEP_FRAC * len(p))):
        why["occluded"] += 1
        return None
    seen = round(float(keep_o.mean()), 3)   # phần điểm của vật còn thấy sau khi bị vật khác che
    return rest[keep_s], p[keep_o], b, {**info, "dz": round(float(dz), 3), "seen": seen, **({"free": True} if free else {}), **({"contra": True} if contra else {}), **({"loose": True} if loose else {})}


def tip(p, b, pose):
    """Lật vật quanh trục dọc thân, tại chỗ: side = nằm nghiêng (90°), roof = lật ngửa (180°).

    Hộp vẫn chỉ xoay quanh trục z nên mọi phần còn lại của pipeline dùng được: lật 90° thì đổi chỗ rộng ↔ cao.
    ponytail: điểm là mặt mà cảm biến từng thấy khi vật đứng thẳng, chỉ xoay đi; gầm xe thật sẽ cho điểm khác.
    """
    if pose not in ("side", "roof"):
        return
    c, s = math.cos(b["yaw"]), math.sin(b["yaw"])
    dx, dy, dz = p[:, 0] - b["x"], p[:, 1] - b["y"], p[:, 2] - b["z"]
    u, v = c * dx + s * dy, -s * dx + c * dy
    v, w = (-dz, v) if pose == "side" else (-v, -dz)
    h0 = b["height"]
    if pose == "side":
        b["width"], b["height"] = b["height"], b["width"]
    lift = (b["height"] - h0) / 2  # giữ đáy hộp ở độ cao cũ
    p[:, 0], p[:, 1], p[:, 2] = b["x"] + c * u - s * v, b["y"] + s * u + c * v, b["z"] + w + lift
    b["z"] += lift
    b["pose"] = pose


def incline(p, b, pitch, roll):
    """Nghiêng vật theo dốc mặt đường quanh tâm hộp (điểm lẫn hộp), sau khi đã xoay yaw.

    ponytail: coi vật nguồn đứng trên mặt phẳng ngang; điểm chỉ xoay đi, không đo lại.
    """
    if not (pitch or roll):
        return
    c = np.array([b["x"], b["y"], b["z"]])
    yaw_only = box_R(dict(b, pitch=0.0, roll=0.0))
    b.update(pitch=float(pitch), roll=float(roll))
    p[:, :3] = (p[:, :3] - c) @ yaw_only @ box_R(b).T + c


def obstacles(scene, g):
    return scene[(scene[:, 2] - g.z(scene[:, 0], scene[:, 1])) > OBST_H[0]]


def place_p1(d, scene, boxes, g, rng, why):
    obst = obstacles(scene, g)
    for _ in range(TRIES):
        dth = float(rng.uniform(0, 2 * math.pi))
        res = fit(d, *rotate(d["pts"], d["box"], dth), scene, boxes, g, obst, why, {"dth": round(dth, 4)})
        if res:
            return res
    return None


def signed(a: float) -> float:
    """Đưa góc về [-π, π) để so độ lệch hai phía (wrap của core trả về [0, 2π))."""
    return (a + math.pi) % (2 * math.pi) - math.pi


def aspect(b: dict) -> float:
    """Góc giữa hướng đầu vật và tia từ cảm biến tới vật: quyết định cảm biến thấy mặt nào của vật."""
    return wrap(b["yaw"] - math.atan2(b["y"], b["x"]))


def place_at(d, scene, boxes, g, obst, x, y, why, yaw=None, free=False, pose=None, size=None, thin=None, max_dz=MAX_DZ, contra=False, loose=False):
    """Đặt tay: xoay vật tới tia đi qua (x, y), rồi dịch dọc tia cho tâm hộp trùng đúng điểm chọn.

    Có yaw thì xoay thêm quanh tâm hộp cho đúng hướng đó; bên gọi phải chọn vật nguồn có aspect lệch ≤ MAX_SPIN.
    size = (dài, rộng, cao): ép kích thước hộp (cùng một vật qua nhiều frame phải có hộp như nhau), giữ nguyên đáy.
    thin = bộ sinh số ngẫu nhiên: vật nguồn ở gần hơn điểm đặt nhiều thì bỏ bớt điểm theo (r nguồn / r đặt)², vì mật độ
    điểm LiDAR giảm theo bình phương khoảng cách. ponytail: chỉ khớp số điểm, không dựng lại đúng các vòng quét.
    """
    b0 = d["box"]
    dth = math.atan2(y, x) - math.atan2(b0["y"], b0["x"])
    p, b = rotate(d["pts"], b0, dth)
    spin = 0.0 if yaw is None else signed(yaw - b["yaw"])
    c, s = math.cos(spin), math.sin(spin)
    u, v = p[:, 0] - b["x"], p[:, 1] - b["y"]
    p[:, 0], p[:, 1] = x + c * u - s * v, y + s * u + c * v
    b.update(x=x, y=y, yaw=wrap(b["yaw"] + spin))
    dr = math.hypot(x, y) - math.hypot(b0["x"], b0["y"])
    if thin is not None and dr > 0:
        p = p[thin.random(len(p)) < (math.hypot(b0["x"], b0["y"]) / math.hypot(x, y)) ** 2]
    if size:
        b["z"] += (size[2] - b["height"]) / 2
        b["length"], b["width"], b["height"] = size
    tip(p, b, pose)
    return fit(d, p, b, scene, boxes, g, obst, why, {"dth": round(dth, 4), "dr": round(dr, 2), "spin": round(spin, 3)}, free, max_dz, contra, loose)


def place_mesh(pk, scene, boxes, g, obst, why, rng):
    """Vật từ mô hình 3D (mesh.py): bắn chùm tia của scene vào mô hình đặt sẵn tại điểm chọn, rồi qua fit như vật khác."""
    yaw = pk["yaw"] if pk.get("yaw") is not None else float(rng.uniform(0, 2 * math.pi))
    d = mesh.donor(pk["label"], scene, pk["x"], pk["y"], yaw, g.z(pk["x"], pk["y"]), rng, pk.get("scale", 1.0))
    if len(d["pts"]) < MIN_PTS:
        why["occluded"] += 1
        return None
    p, b = d["pts"].copy(), dict(d["box"])
    tip(p, b, pk.get("pose"))
    res = fit(d, p, b, scene, boxes, g, obst, why, {"dth": 0.0, "dr": 0.0, "spin": 0.0}, bool(pk.get("free")), contra=bool(pk.get("contra")))
    return res and (d, res)


_SCENES: dict = {}   # (id bảng frame, tên cảnh) -> (bảng frame, số frame, các frame thật của cảnh theo thời gian)


def scene_frames(ds, f0) -> list:
    """Các frame thật cùng cảnh với f0, xếp theo thời gian. Nhớ lại theo bộ dữ liệu: xếp lại cả bộ ở mỗi lần gọi
    từng chiếm một phần mười thời gian dựng thử cảnh nhiều frame."""
    frames = ds["frames"]
    scene = lambda f: f.get("seq", f.get("group"))  # seq: tên chuỗi frame khi group để trống (bản web)
    key = (id(frames), scene(f0))
    hit = _SCENES.get(key)
    if hit is None or hit[0] is not frames or hit[1] != len(frames):   # giữ chính bảng frame trong ô nhớ nên id không bị dùng lại
        if len(_SCENES) >= 512:
            _SCENES.clear()
        seq = sorted((k for k, f in frames.items() if scene(f) == scene(f0) and f.get("source", "real") == "real"),
                     key=lambda k: (frames[k].get("ts", 0), frames[k]["bin"]))
        hit = _SCENES[key] = (frames, len(frames), seq)
    return hit[2]


def in_frame(ds, fid: str, k: str, p) -> dict:
    """Điểm p (hệ cảm biến của frame fid), đứng yên trong hệ toàn cục, nhìn từ frame k: {x, y}.
    Cùng con số với trajectory(ds, fid, p, p, n)[k], nhưng chỉ tính một frame."""
    f0, fk = ds["frames"][fid]["pose"], ds["frames"][k]["pose"]
    q = np.array(fk["R"]).T @ (np.array(f0["R"]) @ [p[0], p[1], 0.0] + np.array(f0["t"]) - np.array(fk["t"]))
    return {"x": round(float(q[0]), 2), "y": round(float(q[1]), 2)}


def trajectory(ds, fid: str, a, b, n: int, speed: float | None = None, whole: bool = False) -> dict:
    """Vật đi thẳng đều từ a tới b (mét, hệ cảm biến của frame fid) qua n frame liên tiếp của cùng scene.

    Trả {id frame: {x, y, yaw}} trong hệ cảm biến của từng frame: vị trí nội suy trong hệ toàn cục theo thời gian, nên
    chuyển động của xe mang cảm biến đã được bù. Cần pose của từng frame (và ts; thiếu ts thì coi các frame cách đều).
    whole: lấy mọi frame của scene (kể cả các frame trước fid) thay cho n frame kể từ fid; vật ở a tại frame đầu, ở b tại frame cuối.
    speed (m/s): đặt theo vận tốc. Vật ở a tại frame fid và đi theo hướng a→b với vận tốc này; b chỉ cho hướng. Cần ts.
    """
    f0 = ds["frames"][fid]
    if "pose" not in f0:
        raise ValueError("Bộ dữ liệu này không có pose của xe nên chưa nội suy được quỹ đạo qua nhiều frame.")
    seq = scene_frames(ds, f0)
    seq = seq if whole else seq[seq.index(fid):][:n]
    R0, t0 = np.array(f0["pose"]["R"]), np.array(f0["pose"]["t"])
    A, B = R0 @ [a[0], a[1], 0.0] + t0, R0 @ [b[0], b[1], 0.0] + t0
    ts = [ds["frames"][k].get("ts") for k in seq]
    if speed is None:
        ts = ts if all(v is not None for v in ts) else list(range(len(seq)))
        frac = lambda t: (t - ts[0]) / (ts[-1] - ts[0]) if len(seq) > 1 else 0.0
    else:
        dist = float(np.linalg.norm(B - A))
        if any(v is None for v in ts):
            raise ValueError("Bộ dữ liệu này không có thời gian của từng frame nên chưa đặt được quỹ đạo theo vận tốc.")
        if dist < 1e-6:
            raise ValueError("Đặt theo vận tốc cần điểm thứ hai khác điểm đầu để biết hướng đi.")
        frac = lambda t: (t - ts[seq.index(fid)]) * speed / dist
    out = {}
    for k, t in zip(seq, ts):
        R, tr = np.array(ds["frames"][k]["pose"]["R"]), np.array(ds["frames"][k]["pose"]["t"])
        p, d = R.T @ (A + frac(t) * (B - A) - tr), R.T @ (B - A)
        out[k] = {"x": round(float(p[0]), 2), "y": round(float(p[1]), 2), "yaw": round(math.atan2(d[1], d[0]), 3)}
    return out


_COLS: dict = {}   # id kho -> (kho, lớp, khoảng cách, góc nhìn) của từng mẫu


def _columns(bank):
    """Lớp, khoảng cách tới cảm biến và góc nhìn (aspect) của mọi mẫu trong kho, xếp thành mảng. Chọn vật nguồn cho một
    điểm đặt là so cả kho (hơn chục nghìn mẫu); so bằng mảng nhanh hơn vòng lặp Python cả chục lần, con số y như cũ."""
    hit = _COLS.get(id(bank))
    if hit is None or hit[0] is not bank or len(hit[1]) != len(bank):   # giữ chính kho trong ô nhớ nên id không bị dùng lại
        if len(_COLS) >= 8:
            _COLS.clear()
        hit = _COLS[id(bank)] = (bank, np.array([str(d["box"]["label"]) for d in bank], dtype=object),
                                 np.array([math.hypot(d["box"]["x"], d["box"]["y"]) for d in bank], float),
                                 np.array([aspect(d["box"]) for d in bank], float))
    return hit[1:]


def insert_one(ds, fid, bank, freq, mode, k, seed, balance=False, why=None, labels=None, picks=None, log=None, spread=False):
    """Chèn k vật vào một scene, hoàn toàn trong bộ nhớ. Trả (points, boxes, dropped).

    labels: chỉ lấy vật nguồn thuộc các lớp này. picks: [{x, y, label, yaw, free, pose, size, track, contra}] thì đặt tay
    đúng các điểm đó theo luật P1 (free = bỏ luật vị trí cho cảnh tai nạn; pose = side | roof cho vật lật; size ép kích
    thước hộp; track = mã quỹ đạo; contra = cố ý đi ngược chiều làn), thay cho chèn ngẫu nhiên; kết quả từng điểm ghi vào log.
    spread: mỗi vật bốc ngẫu nhiên một dải khoảng cách SPREAD_M trước rồi mới bốc vật nguồn trong dải đó. Bốc thẳng trong cả
    kho thì vật chèn dồn về gần, vì vật nguồn gần vừa nhiều hơn vừa dễ đặt hơn.
    """
    why = Counter() if why is None else why
    place = place_p1 if mode == "p1" else place_b0
    fr = ds["frames"][fid]
    scene = read_pts(ds, fr)
    g = ground(ds, fr, scene, fr["boxes"])
    boxes = [dict(b) for b in fr["boxes"]]
    rng = np.random.default_rng([seed, zlib.crc32(fid.encode())])  # b0 và p1 nhận cùng dãy vật nguồn
    sel = [j for j, d in enumerate(bank) if d["group"] != fr.get("group") or d["group"] is None and not d["id"].startswith(fid)]
    cand = [bank[j] for j in sel]
    lab, rad, asp = (a[sel] for a in _columns(bank))   # lớp, khoảng cách, góc nhìn của từng vật nguồn, cùng thứ tự với cand
    for i, pk in enumerate(picks or []):
        w, r, tol = Counter(), math.hypot(pk["x"], pk["y"]), max(1.0, MAX_DR * math.hypot(pk["x"], pk["y"]))
        az, yaw, free, size = math.atan2(pk["y"], pk["x"]), pk.get("yaw"), bool(pk.get("free")), pk.get("size")
        extra = {k: pk[k] for k in ("track",) if pk.get(k) is not None}
        if pk.get("label") in mesh.names():  # lớp chỉ có ở dạng mô hình 3D (bò, trâu): không cần vật nguồn
            hit = place_mesh(pk, scene, boxes, g, obstacles(scene, g), w, rng)
            if hit:
                scene = np.vstack([hit[1][0], hit[1][1]])
                boxes.append(dict(hit[1][2], synthetic=True, donor=hit[0]["id"], pick=i, **hit[1][3], **extra))
            why.update(w)
            if log is not None:
                log.append({"placed": bool(hit), "why": dict(w), "tried": 1, "nearest": None, "yaw_near": None})
            continue
        # Đặt tay ở xa: mặt đất tại điểm đặt lệch so với chỗ của vật nguồn nhiều hơn (mặt đường dốc, cảm biến hơi chúi).
        # Nới ngưỡng theo khoảng cách (0,04·r ≈ 2,3° góc ngẩng, cỡ hai vòng quét) và ưu tiên vật nguồn có mặt đất khớp nhất.
        gz_t, dz_max = g.z(pk["x"], pk["y"]), math.inf if free else max(MAX_DZ, 0.04 * r)
        # Người đi bộ gần như tròn xoay với LiDAR 32 tia nên hướng nào cũng nhận; vẫn ưu tiên vật nguồn gần đúng góc nhìn.
        spin_max = math.pi if free or str(pk.get("label", "")).lower().startswith("ped") else MAX_SPIN  # cảnh tai nạn: hướng nào cũng nhận, vẫn ưu tiên vật nguồn gần đúng góc nhìn
        mismatch = (lambda q: sum(abs(q[k] - v) / v for k, v in zip(("length", "width", "height"), size))) if size else (lambda q: 0.0)
        score = lambda t: (t[0] / tol + t[1] / MAX_SPIN + 2 * mismatch(cand[t[2]]["box"])
                           + (0.0 if free else abs(gz_t - cand[t[2]]["gz"]) / dz_max))
        level = lambda t: abs(gz_t - cand[t[2]]["gz"]) <= dz_max
        # vật nguồn cùng lớp, gần về khoảng cách (mật độ điểm còn đúng) và, nếu chọn hướng, gần về góc nhìn
        # (cảm biến phải thấy đúng mặt đó của vật): (lệch khoảng cách, lệch góc nhìn, chỉ số)
        js = np.flatnonzero(lab == pk["label"]) if pk.get("label") else np.arange(len(cand))
        near = list(zip(np.abs(rad[js] - r).tolist(),
                        [0.0] * len(js) if yaw is None else np.abs((asp[js] + az - yaw + math.pi) % (2 * math.pi) - math.pi).tolist(),   # như signed()
                        js.tolist()))
        in_r = [t for t in near if t[0] <= tol]
        if pk.get("donor"):  # người dùng chọn đúng một mẫu trong kho: bỏ điều kiện khoảng cách và góc nhìn, luật đặt vẫn giữ
            ok = [j for j, d in enumerate(cand) if d["id"] == pk["donor"]]
            near = in_r = []
        else:
            ok = None
        per = Counter()   # tối đa 3 vật nguồn mỗi scene nguồn: các khung liền nhau chứa cùng một vật, thử lại chỉ phí lượt
        thin = rng if ok else None   # place_at chỉ bỏ bớt điểm khi mẫu ở gần hơn điểm đặt
        if ok is None:
            ok, thin = [], None
            for dr, da, j in sorted(filter(level, in_r), key=score):
                key = cand[j]["group"] or cand[j]["id"]
                if da <= spin_max and per[key] < 3 and len(ok) < TRIES:
                    per[key] += 1
                    ok.append(j)
        if not ok and not pk.get("donor"):
            # Không có vật nguồn ở khoảng cách tương tự: lấy vật nguồn ở GẦN hơn (tới 3 lần) rồi bỏ bớt điểm cho đúng mật độ.
            # Vật nguồn ở xa hơn thì không dùng được, vì không bịa thêm điểm.
            far = sorted((t for t in near if tol < r - math.hypot(cand[t[2]]["box"]["x"], cand[t[2]]["box"]["y"]) <= 2 * r / 3
                          and t[1] <= spin_max and level(t)), key=score)
            for dr, da, j in far:
                key = cand[j]["group"] or cand[j]["id"]
                if per[key] < 3 and len(ok) < TRIES:
                    per[key] += 1
                    ok.append(j)
            thin = rng if ok else None
        obst = obstacles(scene, g)
        hit = next(((j, res) for j in ok
                    if (res := place_at(cand[j], scene, boxes, g, obst, pk["x"], pk["y"], w, yaw, free, pk.get("pose"), size, thin, dz_max, bool(pk.get("contra"))))), None)
        if not hit and not pk.get("donor"):   # vòng nới: xem LOOSE_* ở đầu file
            dz2, seen, ok2 = 2 * dz_max, set(ok), []
            round_ = lambda q: max(q["length"], q["width"]) < LOOSE_ROUND
            pool = sorted((t for t in near if t[2] not in seen and rad[t[2]] - r <= max(2.0, LOOSE_DR * r)
                           and abs(gz_t - cand[t[2]]["gz"]) <= dz2
                           and t[1] <= (math.pi if free or round_(cand[t[2]]["box"]) else LOOSE_SPIN)), key=score)
            for dr, da, j in pool:
                key = cand[j]["group"] or cand[j]["id"]
                if per[key] < 3 and len(ok2) < TRIES:
                    per[key] += 1
                    ok2.append(j)
            hit = next(((j, res) for j in ok2
                        if (res := place_at(cand[j], scene, boxes, g, obst, pk["x"], pk["y"], w, yaw, free, pk.get("pose"), size, rng, dz2, bool(pk.get("contra")), True))), None)
            ok = ok + ok2
        if not ok:
            w["donor_unfit" if pk.get("donor") else "dz" if in_r and not any(map(level, in_r)) else "no_yaw" if in_r else "no_donor"] += 1
        if hit:
            scene = np.vstack([hit[1][0], hit[1][1]])
            boxes.append(dict(hit[1][2], synthetic=True, donor=cand[hit[0]]["id"], pick=i, **hit[1][3], **extra))
        why.update(w)
        if log is not None:
            best = min(in_r, key=lambda t: t[1], default=None)  # hướng gần nhất mà kho có vật nguồn
            log.append({"placed": bool(hit), "why": dict(w), "tried": len(ok),
                        "nearest": round(float(min(t[0] for t in near)), 1) if near else None,
                        "yaw_near": None if yaw is None or not best else round(wrap(aspect(cand[best[2]]["box"]) + az), 3)})
    if picks is not None:
        return (scene, *recount(scene, boxes))
    if labels:
        cand = [d for d in cand if d["box"]["label"] in labels]
    w = np.array([1 / freq[d["box"]["label"]] if balance else 1.0 for d in cand])
    order = rng.choice(len(cand), size=len(cand) if spread else min(len(cand), k * 10), replace=False, p=w / w.sum()) if cand else []
    bands: dict = {}   # dải khoảng cách -> vật nguồn chờ thử; không spread thì mọi vật chung một dải
    for j in order:
        band = bands.setdefault(int(rng_m(cand[j]["box"]) // SPREAD_M) if spread else 0, [])
        if len(band) < k * 10:
            band.append(j)
    placed = 0
    while placed < k and bands:
        key = sorted(bands)[rng.integers(len(bands))] if spread else 0   # không spread: không đụng rng, kết quả y như cũ
        res = None
        while bands[key] and res is None:
            j = bands[key].pop(0)
            res = place(cand[j], scene, boxes, g, rng, why)
        if res is None:
            del bands[key]
            continue
        scene, obj, b, info = res
        scene = np.vstack([scene, obj])
        boxes.append(dict(b, synthetic=True, donor=cand[j]["id"], **info))
        placed += 1
    return (scene, *recount(scene, boxes))  # vật thật bị bóng che xoá hết điểm thì bỏ nhãn


_W: dict = {}   # tham số chung của tiến trình con (--jobs), gửi một lần lúc khởi tạo thay vì mỗi frame


def _init(*args):
    _W["args"] = args


def _job(fid):
    ds, bank, freq, mode, k, seed, balance, labels, picks, out, spread = _W["args"]
    why = Counter()
    scene, boxes, dropped = insert_one(ds, fid, bank, freq, mode, k, seed, balance, why, labels,
                                       picks.get(fid) if picks else None, spread=spread)
    scene.astype(np.float32).tofile(out / f"points/{fid}__{mode}.bin")
    return boxes, dropped, why


def run(ds, out: Path, mode: str, k: int, seed: int, targets=None, balance=False, tick=None,
        labels=None, picks=None, bank=None, jobs: int = 1, spread=False) -> dict:
    """targets: N scene đầu, hoặc danh sách id scene. picks: {id scene: [{x, y, label}]} cho đặt tay.
    jobs > 1: chạy song song nhiều tiến trình; kết quả giống hệt jobs = 1 vì mỗi frame có seed riêng."""
    t0 = time.perf_counter()
    bank = build_bank(ds) if bank is None else bank   # [] là kho rỗng có chủ ý (chỉ dùng mô hình 3D), không dựng lại
    t_bank = time.perf_counter() - t0
    freq = Counter(d["box"]["label"] for d in bank)
    (out / "points").mkdir(parents=True, exist_ok=True)
    frames, why = {}, Counter()
    manifest = (out / "manifest.jsonl").open("w")
    ids = [f for f in sorted(ds["frames"]) if ds["frames"][f].get("source", "real") == "real"]
    ids = [f for f in targets if f in ids] if isinstance(targets, list) else ids[:targets]
    t1 = time.perf_counter()
    args = (ds, bank, freq, mode, k, seed, balance, labels, picks, out, spread)
    ex = None
    if jobs > 1:
        from concurrent.futures import ProcessPoolExecutor  # nhập muộn: Pyodide (bản web) không có tiến trình con
        ex = ProcessPoolExecutor(jobs, initializer=_init, initargs=args)
    else:
        _init(*args)
    for fid, (boxes, dropped, w) in zip(ids, ex.map(_job, ids) if ex else map(_job, ids)):
        fr = ds["frames"][fid]
        why.update(w)
        if tick:
            tick()  # báo tiến độ cho giao diện
        new_id = f"{fid}__{mode}"
        rel = f"points/{new_id}.bin"
        parent = _abs(ds, fr["bin"])
        frames[new_id] = {"bin": rel, "dim": fr.get("dim", 4), "group": fr.get("group"), "source": "synthetic",
                          "parent": fid, "parent_bin": str(parent), "parent_dim": fr.get("dim", 4),
                          "boxes": boxes, "dropped": dropped, **{k: fr[k] for k in FRAME_KEYS if k in fr},
                          "provenance": {"generator": "lidar-scene-studio/insert.py", "version": VERSION, "mode": mode,
                                         "seed": seed, "k": k, "balance": balance, "spread": spread,
                                         "labels": sorted(labels) if labels else None, "manual": bool(picks),
                                         "parent_sha256": sha256(parent)}}
        if fr.get("seg"):
            frames[new_id]["parent_seg"] = str(_abs(ds, fr["seg"]))
        manifest.write(json.dumps({"scene": new_id, **frames[new_id]["provenance"], "parent": fid,
                                   "inserted": [b for b in boxes if b.get("synthetic")],
                                   "dropped_labels": len(dropped)}, ensure_ascii=False) + "\n")
    manifest.close()
    if ex:
        ex.shutdown()
    dt = time.perf_counter() - t1
    n_ins = sum(b.get("synthetic", False) for f in frames.values() for b in f["boxes"])
    stats = {"mode": mode, "scenes": len(frames), "inserted": n_ins, "bank": len(bank), "bank_s": round(t_bank, 2),
             "seconds": round(dt, 2), "scenes_per_hour_machine": round(3600 * len(frames) / max(dt, 1e-9)),
             "rejects": dict(why)}
    save_ds({"name": f"{ds.get('name', 'ds')}-{mode}", "stats": stats, "frames": frames,
             **{k: ds[k] for k in META_KEYS if k in ds}}, out / "dataset.json")
    return stats


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ds", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--mode", choices=["b0", "p1"], default="p1")
    ap.add_argument("--k", type=int, default=3, help="số vật chèn mỗi scene")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--targets", type=int, help="chỉ lấy N scene đầu")
    ap.add_argument("--balance", action="store_true", help="ưu tiên lớp hiếm (xác suất ∝ 1/tần suất lớp)")
    ap.add_argument("--labels", nargs="*", help="chỉ chèn các lớp này (mặc định: mọi lớp)")
    ap.add_argument("--spread", action="store_true", help="rải đều vật chèn theo khoảng cách (mặc định dồn về gần)")
    ap.add_argument("--jobs", type=int, default=1, help="số tiến trình chạy song song (chỉ bản máy bàn)")
    a = ap.parse_args()
    print(json.dumps(run(load_ds(a.ds), a.out, a.mode, a.k, a.seed, a.targets, a.balance, labels=a.labels, jobs=a.jobs, spread=a.spread),
                     ensure_ascii=False))
