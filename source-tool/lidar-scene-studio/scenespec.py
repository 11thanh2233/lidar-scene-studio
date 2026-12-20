"""scenespec.py — bản mô tả cảnh: AI (hoặc người) viết cảnh cần gì, file này đổi thành các vị trí đặt tay cho insert.py.

Bản mô tả nói bằng nghĩa (vật gì, bao nhiêu, ở làn nào, cách xe bao xa, đứng yên hay đi, thời tiết gì), không nói toạ độ.
compile() chọn frame, tìm chỗ đặt được trong vùng yêu cầu, và trả đúng định dạng đặt tay của lô:
{id frame: [{x, y, label, yaw, free, pose, size, track}]}. Mọi vật vẫn qua insert.fit và checker của validate.py;
ở đây không có đường nào bỏ qua hai phép kiểm đó.

  python3 scenespec.py                                   # tự kiểm trên dữ liệu dựng sẵn
  python3 scenespec.py --ds data/nusc_plus.json --spec scenarios/gia-suc-qua-duong.json --preview 3
  python3 scenespec.py --ds data/nusc_plus.json --spec scenarios/gia-suc-qua-duong.json --run out/spec_gia_suc
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # để chạy được với python3 -I

import argparse
import json
import math
import zlib
from collections import Counter
from contextlib import contextmanager

import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree

import core
import insert
import mesh
import validate
import weather
from core import OBST_H, WRONG_WAY, load_ds, read_pts, wrap

ZONES = ("ego_lane", "oncoming_lane", "road", "roadside", "crossing", "anywhere")
HEADINGS = ("along", "against", "across", "random")
MOTIONS = ("static", "cross", "along", "turn")
MODELS = ("none", "naive", "fog", "rain", "sensor")
WX = {"v": (50.0, 20, 600), "rate": (25.0, 1, 200), "p": (0.3, 0.05, 0.9), "wet": (1.0, 0, 1), "spray": (0.0, 0, 1),
      "rings": (2.0, 0, 16), "sector": (30.0, 0, 180), "ghosts": (300.0, 0, 5000)}
VIEW_M = 60.0     # ô ±60 m quanh cảm biến, như đặt tay
MAX_PICKS = 12    # số vật tối đa mỗi frame, như app.py
MAX_FRAMES = 500  # số frame tối đa của một lô đặt tay
TRIES = 8         # số ô thử cho mỗi vật
LANE_HALF = 1.75  # nửa bề rộng một làn (m)
MAX_FAILS = 20    # bỏ cuộc sau chừng này × (1 + số cảnh đã đạt) cảnh liên tiếp không đặt được: bản mô tả có lẽ đòi điều dữ liệu không có
LANE_TURN = 0.12  # vật bám làn bẻ lái nhiều nhất chừng này mỗi mét (rad/m, tức bán kính cua khoảng 8 m)
PACE = 0.1        # thành viên thứ hai trở đi của một mục objects đi nhanh/chậm hơn tốc độ ghi trong bản mô tả tối đa chừng này
EGO_GAP = 5.0     # đoạn nhiều frame: vật phải cách xe mang cảm biến ít nhất chừng này ở mọi frame (m)

REFERENCE = """Scene spec (JSON). You describe the scene by meaning; the tool finds coordinates and enforces physics.

{
  "name": str, "prompt": str (the user's request, kept for the dataset card), "seed": int,
  "frames": {
    "where": {"desc_any": [str], "desc_all": [str], "location": [str], "max_objects": int, "has_labels": [label],
              "min_road_m2": number},
    "scenes": int   (how many scenes you ask for; fewer are returned if the data runs out, and the report says so),
    "length": int   (consecutive frames per scene; 1 = still scene; >1 needs a dataset with ego pose),
    "drive_side": "right" | "left"   (default: by location; nuScenes Boston right, Singapore left)
  },
  "objects": [ {
    "label": a class of the dataset or a 3D model name,
    "count": int | [min, max]   (per scene; a scene that cannot reach min is dropped and reported),
    "where": {"zone": ZONE, "range": [min_m, max_m] from the ego vehicle, "side": "left" | "right" | "any",
              "ahead": true   (only in the corridor in front of the ego vehicle, within 8 m of its axis, in every frame; crossing and ego_lane are always ahead, so this is for
              the other zones, e.g. an accident scene "right in front of the car" = zone anywhere + ahead true),
              "hidden_by": {"label": [label], "visible": [lo, hi]}   (optional: stand in the sensor shadow of a real,
              non-moving object of these classes, so only a fraction lo..hi of the object's points stays visible;
              default [0.25, 0.7]; 0.25 is the floor of the occlusion check),
              "near": {"label": [label], "max_m": metres}   (optional: within max_m of the footprint of a real object of
              these classes, e.g. a child next to a parked car = {"label": ["car"], "max_m": 3}; a scene with no such
              object nearby is skipped)},
    "heading": "along" | "against" (wrong-way on purpose: the lane-direction rule is lifted for it) | "across" | "random" | radians,
    "pose": "side" | "roof"   (overturned object),
    "group": {"spacing": [min_m, max_m]}   (members stay this far from their nearest neighbour, never overlapping),
    "motion": {"type": "static" | "cross" | "along" | "turn", "speed": m/s, "angle": radians}   (moves along its heading;
              "turn" bends the path evenly by "angle" over the scene: + left, - right, 3.14 = U-turn; a turning object
              crosses lanes, so the lane-direction rule is lifted for it)
  } ],
  "weather": {"model": "none" | "rain" | "fog" | "naive" | "sensor", "rate": mm/h (rain), "v": visibility m (fog),
              "p": drop fraction (naive), "wet": 0..1, "spray": 0..1,
              "rings": dead laser rings, "sector": blocked azimuth in degrees, "ghosts": crosstalk ghost points (sensor:
              a sensor fault, not weather; untested against real faulty data)}
}

ZONE: ego_lane (the lane ahead of the ego vehicle), oncoming_lane, road (any drivable place), roadside (within 2 m of
the road edge; vehicles stay on the road, pedestrians may stand on the sidewalk), crossing (on the road, ahead, within
8 m of the ego axis), anywhere (no position rules: accident scenes; anywhere around the car, behind it too, unless
"ahead": true).
"objects" may be empty: the run only applies weather to the selected frames.
Yield: every filter shrinks the pool of usable scenes, and a scene is dropped unless every object reaches its min
count (in every frame of a multi-frame scene). To get the number of scenes asked for:
- leave frames.where empty unless the request names a kind of place; on a small dataset a desc filter can leave only
  a handful of candidate scenes;
- keep moving scenes short: length 4-6 frames (about 2-3 s) is enough to show the motion;
- a moving object needs a believable speed for its class (m/s): pedestrian 1-1.6 (running up to 3), child 1-2,
  animal 0.8-1.5, bicycle 3-5, motorcycle 6-10, car 6-12, bus or truck 5-9, construction vehicle 2-4; a speed the
  request states wins over these ranges: convert it to m/s (km/h / 3.6, mph x 0.447) and keep it within 0.1-30;
- put moving objects at range [6, 30]: farther out the LiDAR barely sees the ground, the object has few points and
  the motion is hard to see;
- "along" follows the lane through bends, and the second and later members of one objects entry move up to 10 %
  faster or slower than "speed", so a group does not slide as one block; for traffic in both directions use zone
  "road": each object takes the direction of the lane it stands in;
- set count min to the smallest number that still matches the request ("a group of children" -> [2, 4], not [3, 4]);
- widen range rather than narrow it.
Measured on nuScenes mini: children crossing with a desc filter, length 10, count [3, 4] gave 2 of 10 scenes; no
filter, length 6, count [2, 4] gave 8 of 10.
desc_* and location match case-insensitive substrings of the frame's scene description and location.
Every object still passes the insertion checks (ground, drivable area, overlap, lane direction, occlusion). Rejected
objects come back with a reason: dz, off_road, overlap, wrong_way, occupied, occluded, no_donor, no_yaw, no_cell
(no free cell in that zone and range), no_cover (no hidden_by occluder in range), no_near (no "near" object in range), too_visible
(nothing hides enough of it there), path_off_road (a moving object would leave the road), no_ground (the LiDAR sees too little road
under a moving object somewhere on its path: usually too far from the ego vehicle or behind something), ego_path (the ego vehicle would drive through the object), behind (with ahead: the ego vehicle would pass the object), or a checker code E1..E5. Change the spec and preview again."""


# ---------------------------------------------------------------- kiểm bản mô tả
def _span(v, lo, hi):
    """Số, hoặc [nhỏ, lớn] -> (nhỏ, lớn) nằm trong [lo, hi]; sai thì None."""
    v = [v, v] if isinstance(v, (int, float)) and not isinstance(v, bool) else v
    ok = (isinstance(v, (list, tuple)) and len(v) == 2 and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v)
          and lo <= v[0] <= v[1] <= hi)
    return (v[0], v[1]) if ok else None


def labels_of(ds) -> set:
    return {b["label"] for f in ds["frames"].values() for b in f["boxes"]} | set(mesh.names())


def normalize(spec, ds) -> dict:
    """Bản sao của spec với tên lớp viết đúng như trong bộ dữ liệu ("car" -> "Car" ở VF). Lớp không có thì giữ nguyên."""
    have = {l.lower(): l for l in labels_of(ds)}
    have.update({label.lower():label for label in ds.get("synthetic_classes",[])})
    objs = [dict(o, label=have.get(str(o.get("label", "")).lower(), o.get("label"))) if isinstance(o, dict) else o
            for o in spec.get("objects") or []] if isinstance(spec, dict) and isinstance(spec.get("objects"), list) else None
    return dict(spec, objects=objs) if objs is not None else spec


def validate_spec(spec, ds) -> list[str]:
    """Danh sách lỗi của bản mô tả, viết cho người (và AI) đọc để sửa. Rỗng = dùng được."""
    err, spec = [], normalize(spec, ds)

    def obj(d, allowed, where):
        if not isinstance(d, dict):
            err.append(f"{where}: phải là một object JSON.")
            return {}
        for k in sorted(set(d) - set(allowed)):
            err.append(f"{where}: không có trường '{k}'. Trường hợp lệ: {', '.join(allowed)}.")
        return d

    def strs(d, k, where):
        if k in d and not (isinstance(d[k], list) and all(isinstance(s, str) for s in d[k])):
            err.append(f"{where}.{k}: phải là danh sách chuỗi.")

    s = obj(spec, ("name", "prompt", "dataset", "seed", "frames", "objects", "weather"), "spec")
    have, has_pose = labels_of(ds) | set(ds.get("synthetic_classes",[])), all("pose" in f for f in ds["frames"].values())
    fr = obj(s.get("frames", {}), ("where", "scenes", "length", "drive_side"), "frames")
    w = obj(fr.get("where", {}), ("desc_any", "desc_all", "location", "max_objects", "has_labels", "min_road_m2"), "frames.where")
    for k in ("desc_any", "desc_all", "location", "has_labels"):
        strs(w, k, "frames.where")
    scenes, length = _span(fr.get("scenes", 30), 1, MAX_FRAMES), _span(fr.get("length", 1), 1, 40)
    if not scenes or not length or scenes[0] != scenes[1] or length[0] != length[1]:
        err.append(f"frames.scenes phải là số nguyên từ 1 tới {MAX_FRAMES}, frames.length từ 1 tới 40.")
    elif scenes[0] * length[0] > MAX_FRAMES:
        err.append(f"frames.scenes × frames.length = {scenes[0] * length[0]} vượt trần {MAX_FRAMES} frame mỗi lô. Giảm một trong hai.")
    if fr.get("drive_side", "right") not in ("right", "left"):
        err.append("frames.drive_side: 'right' hoặc 'left'.")
    multi = bool(length) and length[1] > 1
    if multi and not has_pose:
        err.append("frames.length > 1 cần vị trí xe (pose) của từng frame; bộ dữ liệu này không có. Đặt frames.length = 1.")
    objects = s.get("objects", [])
    if not isinstance(objects, list) or len(objects) > 6:
        err.append("objects: phải là danh sách, tối đa 6 mục.")
        objects = []
    for i, o in enumerate(objects):
        at = f"objects[{i}]"
        o = obj(o, ("label", "count", "where", "heading", "pose", "group", "motion"), at)
        if o.get("label") not in have:
            err.append(f"{at}.label: '{o.get('label')}' không có trong bộ dữ liệu hay mô hình 3D. Có: {', '.join(sorted(have))}.")
        if not _span(o.get("count", 1), 1, MAX_PICKS):
            err.append(f"{at}.count: số nguyên hoặc [nhỏ, lớn], từ 1 tới {MAX_PICKS}.")
        wh = obj(o.get("where", {}), ("zone", "range", "side", "ahead", "hidden_by", "near"), f"{at}.where")
        if "near" in wh:
            nb = obj(wh["near"], ("label", "max_m"), f"{at}.where.near")
            lab = [nb.get("label")] if isinstance(nb.get("label"), str) else nb.get("label")
            real = labels_of(ds) - set(mesh.names())
            if not (isinstance(lab, list) and lab and all(isinstance(x, str) and x in real for x in lab)):
                err.append(f"{at}.where.near.label: lớp vật thật của bộ dữ liệu (chuỗi hoặc danh sách). Có: {', '.join(sorted(real))}.")
            if not _span(nb.get("max_m"), 0.1, 20):
                err.append(f"{at}.where.near.max_m: khoảng cách tới mép vật đó, từ 0,1 tới 20 m.")
        if "hidden_by" in wh:
            hb = obj(wh["hidden_by"], ("label", "visible"), f"{at}.where.hidden_by")
            lab = [hb.get("label")] if isinstance(hb.get("label"), str) else hb.get("label")
            real = labels_of(ds) - set(mesh.names())
            if not (isinstance(lab, list) and lab and all(isinstance(x, str) and x in real for x in lab)):
                err.append(f"{at}.where.hidden_by.label: lớp vật thật của bộ dữ liệu (chuỗi hoặc danh sách). Có: {', '.join(sorted(real))}.")
            if "visible" in hb and not (_span(hb["visible"], 0, 1) and hb["visible"][0] < hb["visible"][1]):
                err.append(f"{at}.where.hidden_by.visible: [nhỏ, lớn], tỉ lệ điểm còn thấy, 0 ≤ nhỏ < lớn ≤ 1.")
        if wh.get("zone", "road") not in ZONES:
            err.append(f"{at}.where.zone: một trong {', '.join(ZONES)}.")
        if "range" in wh and not (_span(wh["range"], 0, VIEW_M) and wh["range"][0] < wh["range"][1]):
            err.append(f"{at}.where.range: [gần, xa] tính bằng mét, 0 ≤ gần < xa ≤ {VIEW_M:.0f}.")
        if wh.get("side", "any") not in ("left", "right", "any"):
            err.append(f"{at}.where.side: 'left', 'right' hoặc 'any'.")
        if not isinstance(wh.get("ahead", False), bool):
            err.append(f"{at}.where.ahead: true hoặc false.")
        h = o.get("heading", "random")
        if h not in HEADINGS and not (isinstance(h, (int, float)) and not isinstance(h, bool) and math.isfinite(h)):
            err.append(f"{at}.heading: một trong {', '.join(HEADINGS)}, hoặc góc radian.")
        if o.get("pose") not in (None, "side", "roof"):
            err.append(f"{at}.pose: 'side' hoặc 'roof'.")
        if "group" in o:
            sp = obj(o["group"], ("spacing",), f"{at}.group").get("spacing")
            if not (_span(sp, 0.5, 15) and sp[0] < sp[1]):
                err.append(f"{at}.group.spacing: [nhỏ, lớn] tính bằng mét, 0,5 ≤ nhỏ < lớn ≤ 15.")
        if "motion" in o:
            mo = obj(o["motion"], ("type", "speed", "angle"), f"{at}.motion")
            if mo.get("type", "static") not in MOTIONS:
                err.append(f"{at}.motion.type: một trong {', '.join(MOTIONS)}.")
            elif mo.get("type", "static") != "static":
                if not _span(mo.get("speed"), 0.1, 30):
                    err.append(f"{at}.motion.speed: tốc độ m/giây, từ 0,1 tới 30.")
                if mo["type"] == "turn" and not (_span(mo.get("angle"), -math.pi, math.pi) and abs(mo["angle"]) >= 0.2):
                    err.append(f"{at}.motion.angle: góc rẽ (radian) cho cả đoạn, 0,2 ≤ |góc| ≤ 3,14; dương = rẽ trái, 3,14 = quay đầu.")
                if not multi:
                    err.append(f"{at}.motion: vật di chuyển cần frames.length ≥ 2"
                               + ("." if has_pose else "; bộ dữ liệu này không có vị trí xe theo frame nên chỉ làm được cảnh tĩnh: bỏ motion."))
    wx = obj(s.get("weather", {}), ("model", *WX), "weather")
    if wx.get("model", "none") not in MODELS:
        err.append(f"weather.model: một trong {', '.join(MODELS)}.")
    for k, (_, lo, hi) in WX.items():
        if k in wx and not _span(wx[k], lo, hi):
            err.append(f"weather.{k}: số từ {lo} tới {hi}.")
    if not isinstance(s.get("seed", 42), int):
        err.append("seed: số nguyên.")
    return err


def weather_of(spec) -> dict:
    """Tham số thời tiết đủ trường, đúng dạng app.weather_args trả về."""
    wx = spec.get("weather", {})
    return {"model": wx.get("model", "none"), **{k: float(wx.get(k, d)) for k, (d, _, _) in WX.items()}}


# ---------------------------------------------------------------- chọn frame
def unusable(spec, ds) -> list[str]:
    """Điều kiện lọc frame mà bộ dữ liệu không có trường tương ứng (VF không có desc, location): bỏ qua, ghi chú lại."""
    w = spec.get("frames", {}).get("where", {})
    return [k for k, field in (("desc_any", "desc"), ("desc_all", "desc"), ("location", "location"))
            if w.get(k) and not any(f.get(field) for f in ds["frames"].values())]


def _passes(fr, w) -> bool:
    desc, loc = str(fr.get("desc", "")).lower(), str(fr.get("location", "")).lower()
    return ((not w.get("desc_any") or any(s.lower() in desc for s in w["desc_any"]))
            and all(s.lower() in desc for s in w.get("desc_all", []))
            and (not w.get("location") or any(s.lower() in loc for s in w["location"]))
            and len(fr["boxes"]) <= w.get("max_objects", math.inf)
            and set(w.get("has_labels", [])) <= {b["label"] for b in fr["boxes"]})


def candidates(spec, ds) -> list[list[str]]:
    """Mọi đoạn `length` frame liên tiếp khớp frames.where, không đoạn nào dùng chung frame.

    Thứ tự: xoay vòng qua các scene nguồn, trong mỗi scene thì xáo theo seed, để lô trải đều chứ không dồn vào scene đầu.
    Cùng cách xếp frame với insert.trajectory (theo ts rồi tên file), nên đoạn ở đây khớp quỹ đạo ở đó.
    """
    L, skip = int(spec.get("frames", {}).get("length", 1)), unusable(spec, ds)
    w = {k: v for k, v in spec.get("frames", {}).get("where", {}).items() if k not in skip}
    groups: dict = {}
    for fid, fr in ds["frames"].items():
        if fr.get("source", "real") == "real":
            key = fr.get("seq", fr.get("group"))
            groups.setdefault(fid if key is None else key, []).append(fid)
    rng, per = np.random.default_rng([int(spec.get("seed", 42)), 7]), []
    for key in sorted(groups, key=str):
        seq = sorted(groups[key], key=lambda k: (ds["frames"][k].get("ts", 0), ds["frames"][k]["bin"]))
        ok, chunks, i = [_passes(ds["frames"][k], w) for k in seq], [], 0
        while i + L <= len(seq):
            if all(ok[i:i + L]):
                chunks.append(seq[i:i + L])
                i += L
            else:
                i += 1
        per.append([chunks[j] for j in rng.permutation(len(chunks))])
    return [c[i] for i in range(max(map(len, per), default=0)) for c in per if i < len(c)]


def select(spec, ds, road_m2=None) -> tuple[list[list[str]], int]:
    """(các đoạn được chọn, số đoạn còn thiếu so với frames.scenes). road_m2(id frame) chỉ cần khi có min_road_m2."""
    want, need = int(spec.get("frames", {}).get("scenes", 30)), spec.get("frames", {}).get("where", {}).get("min_road_m2")
    out = []
    for seq in candidates(spec, ds):
        if len(out) == want:
            break
        if need is None or road_m2 is None or road_m2(seq[0]) >= need:
            out.append(seq)
    return out, want - len(out)


# ---------------------------------------------------------------- vùng theo nghĩa, hướng
def forward_yaw(ds) -> float:
    """Hướng tiến của xe mang cảm biến trong hệ LiDAR. nuScenes: +y. KITTI (bản web ghi forward = "x"): +x.
    ponytail: bộ VF của khoá học quay ngược (app.py vẽ nó lật 180°), nhận theo tên; bộ khác thì ghi "forward" vào dataset.json."""
    f = ds.get("forward") or ("-y" if str(ds.get("name", "")).startswith("vf") else "y")
    return {"x": 0.0, "-x": math.pi, "y": math.pi / 2, "-y": -math.pi / 2}[f]


def drive_side(spec, fr) -> str:
    return spec.get("frames", {}).get("drive_side") or ("left" if "singapore" in str(fr.get("location", "")).lower() else "right")


def cells(zone, g, fwd, rng_m=(6.0, 40.0), side="any", drive="right", rng=None, front=False) -> np.ndarray:
    """Tâm các ô 1 m (x, y) thuộc vùng `zone`, cách xe trong khoảng rng_m. Không có bản đồ thì làn là dải thẳng trước xe."""
    m = g.road.shape[0]
    ax = (np.arange(m) + 0.5) * g.c - g.r
    X, Y = np.meshgrid(ax, ax, indexing="ij")
    ahead, lat = X * math.cos(fwd) + Y * math.sin(fwd), -X * math.sin(fwd) + Y * math.cos(fwd)  # lat > 0: bên trái xe
    d = np.hypot(X, Y)
    ok = (d >= rng_m[0]) & (d <= rng_m[1])
    if side != "any":
        ok &= (lat > 0) if side == "left" else (lat < 0)
    if front:   # where.ahead: hành lang trước xe, như vùng crossing nhưng không kèm luật mặt đường
        ok &= (ahead > 0) & (np.abs(lat) <= 8)
    road = g.road
    if zone == "road":
        ok &= road
    elif zone == "roadside":   # dải 2 m hai bên mép đường; fit() tự giữ xe trên đường, người được lên vỉa hè
        ok &= ndimage.binary_dilation(road, iterations=2) & ndimage.binary_dilation(~road, iterations=2) & (road | g.walk) & ~g.obst
    elif zone == "ego_lane":
        ok &= road & (ahead > 0) & (np.abs(lat) <= LANE_HALF)
    elif zone == "crossing":
        ok &= road & (ahead > 0) & (np.abs(lat) <= 8)
    elif zone == "oncoming_lane":
        s = 1 if drive == "right" else -1   # đi bên phải thì làn ngược chiều nằm bên trái
        if g.lane is None:
            ok &= road & (ahead > 0) & (s * lat > LANE_HALF) & (s * lat <= 3 * LANE_HALF)
        else:   # có bản đồ: ô nào thuộc một làn chạy ngược hướng xe. Tra làn chậm nên chỉ thử 150 ô.
            xy = np.column_stack([X[ok & road & (ahead > 0) & (np.abs(lat) <= 12)], Y[ok & road & (ahead > 0) & (np.abs(lat) <= 12)]])
            xy = xy[(rng or np.random.default_rng(0)).permutation(len(xy))[:150]]
            yaws = [g.lane(x, y) for x, y in xy]
            return xy[[y is not None and abs(insert.signed(y - fwd)) > WRONG_WAY for y in yaws]] if len(xy) else xy
    else:   # anywhere
        ok &= ~g.obst
    return np.column_stack([X[ok], Y[ok]])


def shadow(xy, boxes, labels, gap=(0.2, 3.0), edge=0.6) -> np.ndarray:
    """Các ô trong bóng (nhìn từ cảm biến) của một vật thật đứng yên thuộc `labels`: góc phương vị nằm trong góc mà vật
    che, nới thêm `edge` mét mỗi bên (ở giữa bóng thì vật nhỏ bị che kín, ở mép thì lộ một phần), khoảng cách quá mặt
    xa của vật từ gap[0] tới gap[1] mét. Bộ không có trường moving thì nhận mọi hộp."""
    keep = np.zeros(len(xy), bool)
    az, r = np.arctan2(xy[:, 1], xy[:, 0]), np.hypot(xy[:, 0], xy[:, 1])
    for b in boxes:
        if b["label"] not in labels or b.get("moving", False):
            continue
        c, s_ = math.cos(b["yaw"]), math.sin(b["yaw"])
        cx = [b["x"] + u * b["length"] / 2 * c - v * b["width"] / 2 * s_ for u, v in ((1, 1), (1, -1), (-1, 1), (-1, -1))]
        cy = [b["y"] + u * b["length"] / 2 * s_ + v * b["width"] / 2 * c for u, v in ((1, 1), (1, -1), (-1, 1), (-1, -1))]
        a0 = math.atan2(b["y"], b["x"])
        rel = [insert.signed(math.atan2(y, x) - a0) for x, y in zip(cx, cy)]
        far = max(math.hypot(x, y) for x, y in zip(cx, cy))
        d = np.array([insert.signed(a - a0) for a in az])
        m = edge / np.maximum(r, 1.0)
        keep |= (d >= min(rel) - m) & (d <= max(rel) + m) & (r >= far + gap[0]) & (r <= far + gap[1])
    return xy[keep]


def heading(kind, g, x, y, fwd, zone="road"):
    """Hướng đầu của vật (radian, hệ cảm biến), hoặc None = hướng nào cũng được."""
    if isinstance(kind, (int, float)):
        return wrap(float(kind))
    if kind in (None, "random"):
        return None
    if kind == "across":   # vuông góc với hướng xe, quay về phía trục xe (tức đang băng qua đường)
        return wrap(fwd - math.pi / 2 if -x * math.sin(fwd) + y * math.cos(fwd) > 0 else fwd + math.pi / 2)
    lane = g.lane(x, y) if g.lane else None
    along = lane if lane is not None else fwd + (math.pi if zone == "oncoming_lane" else 0.0)
    return wrap(along + (math.pi if kind == "against" else 0.0))


def default_heading(o) -> str:
    kind = o.get("motion", {}).get("type", "static")
    return "across" if kind == "cross" else "along" if kind in ("along", "turn") or str(o["label"]).lower() in core.VEHICLES else "random"


def turn_of(o) -> float:
    """Tổng góc rẽ (rad) của vật trong cả đoạn; 0 = đi thẳng hoặc đứng yên."""
    mo = o.get("motion", {})
    return float(mo.get("angle", 0.0)) if mo.get("type") == "turn" else 0.0


def arc(x, y, yaw, u, k=0.0):
    """Điểm (n×2) và hướng đầu (n) sau quãng đường u (m) tính từ (x, y), hướng ban đầu yaw, độ cong k (rad/m):
    k = 0 đi thẳng, k > 0 rẽ trái."""
    u = np.asarray(u, float)
    th = yaw + k * u
    if abs(k) < 1e-9:
        return np.column_stack([x + u * math.cos(yaw), y + u * math.sin(yaw)]), th
    return np.column_stack([x + (np.sin(th) - math.sin(yaw)) / k, y - (np.cos(th) - math.cos(yaw)) / k]), th


# ---------------------------------------------------------------- đặt vật
class Ctx:
    """Thứ dùng chung khi biên dịch một bản mô tả: dữ liệu, kho vật, và mặt đất đã dựng của các frame vừa xem."""

    def __init__(self, spec, ds, bank, gate=None, existing=None):
        """gate(fid, picks) -> {chỉ số pick: lý do}: phép kiểm thêm của editor (app.editor_gate: thời tiết của tài
        liệu); vật nào gate từ chối thì coi như không đặt được. existing = {id frame: [vật đã có trong tài liệu]}: vật
        mới phải hợp lệ khi đứng cùng các vật đó."""
        self.spec, self.ds, self.bank, self.gate, self.existing = spec, ds, bank, gate, existing or {}
        self.freq, self.seed, self.fwd = Counter(d["box"]["label"] for d in bank), int(spec.get("seed", 42)), forward_yaw(ds)

    def look(self, fr):
        """(mặt đất, điểm vật cản) của frame gốc, đúng thứ checker dùng. Nhớ SEEN frame gần nhất, chung cho mọi lần biên
        dịch: AI dựng thử, sửa, dựng thử lại trên cùng các cảnh, và tạo bộ dữ liệu ngay sau dựng thử, khỏi dựng lại mặt đất."""
        hit = _LOOK.get(id(fr))
        if hit is None or hit[0] is not fr or hit[1] is not fr["boxes"]:   # giữ chính frame trong ô nhớ nên id không bị dùng lại
            while len(_LOOK) >= SEEN:
                _LOOK.pop(next(iter(_LOOK)), None)
            pts = read_pts(self.ds, fr)
            g = core.ground(self.ds, fr, pts, fr["boxes"])
            hit = _LOOK[id(fr)] = (fr, fr["boxes"], (g, pts[g.h > OBST_H[0]]))
        return hit[2]

    def g(self, fid):
        return self.look(self.ds["frames"][fid])[0]

    def road_returns(self, fid, ped=False):
        """(điểm n×3, cây tìm lân cận) của các điểm LiDAR rơi đúng mặt đường (ped: cả vỉa hè) của frame gốc: cao không quá
        0,3 m so với mặt đất, không thuộc hộp nào, và nếu có lidarseg thì mang nhãn mặt đường. Nhớ 64 frame gần nhất."""
        fr = self.ds["frames"][fid]
        hit = _ROAD.get((id(fr), ped))
        if hit is None or hit[0] is not fr or hit[1] is not fr["boxes"]:
            while len(_ROAD) >= 2 * SEEN:
                _ROAD.pop(next(iter(_ROAD)), None)
            g, p = self.g(fid), read_pts(self.ds, fr)[:, :3].astype(float)
            use = (np.abs(g.h) <= 0.30) & (np.hypot(p[:, 0], p[:, 1]) > 1.0)
            seg = core.read_seg(self.ds, fr)
            if seg is not None and len(seg) == len(p):
                use &= np.isin(seg, (24, 26) if ped else (24,))   # 24 mặt đường xe chạy, 26 vỉa hè
            ids = np.flatnonzero(use)
            for b in fr["boxes"]:
                use[ids[core.in_box(p[ids], b, 0.10)]] = False
            hit = _ROAD[(id(fr), ped)] = (fr, fr["boxes"], (p[use], cKDTree(p[use][:, :2]) if use.any() else None))
        return hit[2]

    def road_m2(self, fid) -> float:
        g = self.g(fid)
        return float(g.road.sum() * g.c ** 2)


SEEN = 96   # số frame gốc giữ mặt đất trong bộ nhớ (mỗi frame cỡ 1 MB)
_LOOK: dict = {}   # id frame -> (frame, hộp của nó, (mặt đất, điểm vật cản))
_ROAD: dict = {}   # (id frame, ped) -> (frame, hộp của nó, (điểm mặt đường, cây tìm lân cận))


@contextmanager
def _memo_ground(ctx):
    """insert_one dựng lại mặt đất mỗi lần gọi; ở đây một frame bị gọi vài chục lần, nên cho nó dùng bản đã nhớ.
    ponytail: thay hàm cấp module của insert trong lúc biên dịch. Kết quả như cũ (cùng frame, cùng tham số) nên luồng
    khác gọi insert_one cùng lúc vẫn đúng; muốn sạch hơn thì thêm tham số ground cho insert_one."""
    old = insert.ground
    insert.ground = lambda ds, fr, pts, boxes, **kw: old(ds, fr, pts, boxes, **kw) if kw or ds is not ctx.ds else ctx.look(fr)[0]
    try:
        yield
    finally:
        insert.ground = old


def audit(ctx, fid, picks, last=False) -> list[tuple[bool, dict, float]]:
    """Đặt cả danh sách vào frame rồi chấm từng vật bằng checker của validate.py. Trả [(đạt, lý do, phần điểm còn thấy)]
    theo thứ tự picks. Có ctx.gate thì vật đã đạt còn phải qua gate (đắt hơn nên gọi sau). last=True: bên gọi chỉ đọc
    vật cuối, nên vật cuối trượt ở đây thì khỏi hỏi gate."""
    log = []
    scene, boxes, _ = insert.insert_one(ctx.ds, fid, ctx.bank, ctx.freq, "p1", 0, ctx.seed, picks=picks, log=log)
    seen = {b["pick"]: b.get("seen", 1.0) for b in boxes if b.get("synthetic")}
    out = [(bool(l["placed"]), dict(l["why"]), seen.get(i, 0.0)) for i, l in enumerate(log)]
    g, obst = ctx.look(ctx.ds["frames"][fid])
    for i, b in enumerate(boxes):
        if b.get("synthetic"):
            codes, _ = validate.check_box(b, [o for j, o in enumerate(boxes) if j != i], g, obst, scene, {})
            bad = [c for c in codes if c.startswith("E")]
            if bad:
                out[b["pick"]] = (False, dict.fromkeys(bad, 1), out[b["pick"]][2])
    if ctx.gate and any(ok for ok, _, _ in (out[-1:] if last else out)):
        for i, w in ctx.gate(fid, picks).items():
            if out[i][0]:
                out[i] = (False, dict(w), out[i][2])
    return out


def place(ctx, fid, o, existing, rng, why, drive="right", near=None, yaw=..., reach=0.0, ego=None, seq=None):
    """Tìm một chỗ đặt được cho vật o trong vùng của nó. Trả vị trí đặt tay, hoặc None (lý do cộng vào why).

    near = (các điểm đã đặt, nhỏ, lớn): chỉ lấy ô cách điểm gần nhất trong khoảng đó (thành viên của một nhóm).
    yaw: ép hướng (thành viên nhóm đi cùng hướng con đầu đàn); mặc định tính theo o["heading"].
    reach: quãng đường (m) vật sẽ đi theo hướng đầu trong đoạn nhiều frame; cả quãng đó phải nằm trên vùng đặt được,
    nếu không vật sẽ bị loại ở các frame sau vì ra khỏi đường.
    ego: vị trí xe mang cảm biến ở từng frame của đoạn, trong hệ của frame đầu. Vật phải cách xe ít nhất EGO_GAP ở mọi
    frame, nếu không xe sẽ chạy xuyên qua chỗ vật đứng.
    seq: các frame của đoạn (khi vật di chuyển), để kiểm mặt đường dưới vật ở từng frame.
    """
    g, wh = ctx.g(fid), o.get("where", {})
    zone = wh.get("zone", "road")
    xy = cells(zone, g, ctx.fwd, wh.get("range", (6.0, 40.0)), wh.get("side", "any"), drive, rng, wh.get("ahead", False))
    if near is not None and len(xy):
        d = np.hypot(xy[:, None, 0] - near[0][None, :, 0], xy[:, None, 1] - near[0][None, :, 1]).min(1)
        xy = xy[(d >= near[1]) & (d <= near[2])]
    if not len(xy):
        why["no_cell"] += 1
        return None
    nb = wh.get("near")
    if nb:   # chỉ lấy ô cách mép một vật thật thuộc các lớp này không quá max_m (bối cảnh: trẻ em cạnh xe đỗ)
        lab = {nb["label"]} if isinstance(nb["label"], str) else set(nb["label"])
        d = np.full(len(xy), np.inf)
        for b in ctx.ds["frames"][fid]["boxes"]:
            if b["label"] in lab and not b.get("synthetic"):
                c, s_ = math.cos(b["yaw"]), math.sin(b["yaw"])
                lx, ly = (xy[:, 0] - b["x"]) * c + (xy[:, 1] - b["y"]) * s_, -(xy[:, 0] - b["x"]) * s_ + (xy[:, 1] - b["y"]) * c
                d = np.minimum(d, np.hypot(np.maximum(np.abs(lx) - b["length"] / 2, 0), np.maximum(np.abs(ly) - b["width"] / 2, 0)))
        xy = xy[d <= nb["max_m"]]
        if not len(xy):
            why["no_near"] += 1
            return None
    hb = wh.get("hidden_by")
    if hb:   # chỉ lấy ô trong bóng của vật che; vật che phải là vật thật của frame gốc
        lab = {hb["label"]} if isinstance(hb["label"], str) else set(hb["label"])
        xy = shadow(xy, ctx.ds["frames"][fid]["boxes"], lab)
        if not len(xy):
            why["no_cover"] += 1
            return None
        vis = hb.get("visible", (0.25, 0.7))
    base = None   # kết quả chấm các vật đã có, tính một lần khi có ô đầu tiên đạt
    for x, y in xy[rng.permutation(len(xy))[:TRIES * (5 if hb else 3 if reach else 1)]]:   # ô trong bóng: phần lớn bị loại ngay ở phép kiểm đường đi (rẻ), nên thử nhiều hơn
        x, y = round(float(x + rng.uniform(-0.4, 0.4)), 2), round(float(y + rng.uniform(-0.4, 0.4)), 2)
        t = {"x": x, "y": y, "label": o["label"],
             "yaw": heading(o.get("heading", default_heading(o)), g, x, y, ctx.fwd, zone) if yaw is ... else yaw}
        if zone == "anywhere":
            t["free"] = True
        if o.get("pose"):
            t["pose"] = o["pose"]
        if (o.get("heading") == "against" or turn_of(o)) and zone != "anywhere":
            t["contra"] = True   # cố ý đi ngược chiều, hoặc đang rẽ qua các làn: bỏ luật chiều làn cho riêng vật này
        k = turn_of(o) / reach if reach else 0.0
        if reach:
            t["yaw"] = float(rng.uniform(0, 2 * math.pi)) if t["yaw"] is None else t["yaw"]
            steps, _ = route(g, x, y, t["yaw"], np.arange(0.0, reach + 1.0, 1.0), k, follows(o))
            if "free" not in t and not g._lookup(g.walk if str(o["label"]).lower().startswith("ped") else g.road, steps).all():
                why["path_off_road"] += 1
                continue
            if seq and "free" not in t:   # ở từng frame của đoạn, LiDAR của chính frame đó phải thấy đủ mặt đường dưới vật
                if not all(seated(ctx, k, box_of(ctx, q)) for k, q in track(ctx, seq, t, o, 0).items() if max(abs(q["x"]), abs(q["y"])) <= VIEW_M):
                    why["no_ground"] += 1
                    continue
        if ego is not None:
            at = route(g, x, y, t["yaw"], np.linspace(0.0, 1.0, len(ego)) * reach, k, follows(o))[0] if reach else np.array([x, y])
            if np.hypot(*(at - ego).T).min() < EGO_GAP:
                why["ego_path"] += 1
                continue
            # where.ahead: ở mọi frame vật vẫn trong hành lang trước đầu xe (|lệch ngang| ≤ 8 m), kể cả khi xe rẽ (xét trong hệ cảm biến của từng frame);
            # chừa 1 m vì thành viên nhóm đi nhanh chậm khác nhau tới 10 %
            c_, s_ = math.cos(ctx.fwd), math.sin(ctx.fwd)
            if wh.get("ahead") and seq and any(q["x"] * c_ + q["y"] * s_ < 1.0 or abs(q["y"] * c_ - q["x"] * s_) > 8
                                               for q in track(ctx, seq, t, o, 0).values()):
                why["behind"] += 1
                continue
        res = audit(ctx, fid, [*existing, t], last=True)
        ok, w, seen = res[-1]
        if ok and existing:   # vật mới không được làm hỏng vật đang hợp lệ (che hết điểm của nó, đẩy nó ra khỏi kết quả)
            base = audit(ctx, fid, existing) if base is None else base
            hurt = next((r[1] for b, r in zip(base, res) if b[0] and not r[0]), None)
            if hurt is not None:
                ok, w = False, hurt or {"occluded": 1}
        if ok and hb and not vis[0] <= seen <= vis[1]:
            ok, w = False, {"too_visible" if seen > vis[1] else "occluded": 1}
        if ok:
            return t
        why.update(w)
    return None


def place_all(ctx, fid, o, existing, rng, why, drive="right", reach=0.0, ego=None, seq=None) -> list[dict]:
    """Đặt các vật của một mục objects vào frame: count vật rời, hoặc một nhóm. Chưa tới số tối thiểu thì trả []."""
    lo, hi = (int(v) for v in _span(o.get("count", 1), 1, MAX_PICKS))
    n = min(int(rng.integers(lo, hi + 1)), MAX_PICKS - len(existing))
    sp = o.get("group", {}).get("spacing")
    if n < lo:
        why["too_many"] += 1
        return []
    if not sp:
        out = []
        for k in range(n):
            if len(out) + n - k < lo:   # không còn đủ lượt để đạt số tối thiểu
                break
            t = place(ctx, fid, o, existing + out, rng, why, drive, reach=reach, ego=ego, seq=seq)
            if t:
                out.append(t)
        return out if len(out) >= lo else []
    for _ in range(5):   # thử tối đa 5 con đầu đàn
        a = place(ctx, fid, o, existing, rng, why, drive, reach=reach, ego=ego, seq=seq)
        if a is None:
            continue
        out = [a]
        for _ in range(n - 1):
            lean = None if a["yaw"] is None else wrap(a["yaw"] + float(rng.uniform(-0.26, 0.26)))   # lệch tối đa 15°
            t = place(ctx, fid, dict(o, where=dict(o.get("where", {}), range=(0.0, VIEW_M))), existing + out, rng, why, drive,
                      near=(np.array([[p["x"], p["y"]] for p in out]), sp[0], sp[1]), yaw=lean, reach=reach, ego=ego, seq=seq)
            if t:
                out.append(t)
        if len(out) >= lo:
            return out
    return []


def seated(ctx, fid, b) -> bool:
    """Mặt đường dưới hộp b có đủ điểm LiDAR thật để đặt vật cho chắc không. Cùng phép kiểm mặt đất của P1–P2
    (p1_p2/p2_ground.py, GroundContact.surface và plan), để lộ trình chọn ở đây không bị P1–P2 từ chối về sau:
    ít nhất 12 điểm mặt đường quanh hộp, khớp một mặt phẳng (65% điểm lệch không quá 12 cm, độ dốc không quá 10%),
    mọi điểm mẫu của đáy hộp cách một điểm thật không quá 2,5 m, và mặt phẳng đó không lệch lưới mặt đất quá 25 cm.
    Bản này chặt hơn P1–P2 một chút: không mượn điểm mặt đường của các frame kề."""
    pts, tree = ctx.road_returns(fid, str(b["label"]).lower().startswith("ped"))
    if tree is None:
        return False
    c = np.array([b["x"], b["y"]], float)
    p = pts[tree.query_ball_point(c, math.hypot(b["length"], b["width"]) / 2 + 2.5)]
    if len(p) < 12:
        return False
    X, keep = np.c_[p[:, :2] - c, np.ones(len(p))], np.ones(len(p), bool)
    for _ in range(3):   # khớp mặt phẳng, bỏ điểm lệch, khớp lại
        if keep.sum() < 12:
            return False
        coef = np.linalg.lstsq(X[keep], p[keep, 2], rcond=None)[0]
        keep = np.abs(p[:, 2] - X @ coef) <= 0.12
    if keep.sum() < 12 or keep.mean() < 0.65:
        return False
    coef = np.linalg.lstsq(X[keep], p[keep, 2], rcond=None)[0]
    if np.percentile(np.abs(p[keep, 2] - X[keep] @ coef), 80) > 0.08 or np.hypot(coef[0], coef[1]) > 0.10:
        return False
    cy, sy = math.cos(b["yaw"]), math.sin(b["yaw"])
    local = np.array([(i * b["length"] / 2, j * b["width"] / 2) for i in (-1, 0, 1) for j in (-1, 0, 1)])
    samples = c + local @ np.array([[cy, sy], [-sy, cy]])
    if cKDTree(p[keep, :2]).query(samples)[0].max() > 2.5:
        return False
    return bool(np.abs(np.c_[samples - c, np.ones(9)] @ coef - np.asarray(ctx.g(fid).z(samples[:, 0], samples[:, 1]))).max() <= 0.25)


def box_of(ctx, pick) -> dict:
    """Hộp để kiểm mặt đất cho một vị trí đặt: cỡ ghi trong vị trí, không có thì cỡ vật nguồn cùng lớp, không có nữa thì 4,5 × 2 m."""
    size = pick.get("size") or donor_size(ctx.bank, pick["label"], math.hypot(pick["x"], pick["y"])) or [4.5, 2.0, 1.6]
    return {"x": pick["x"], "y": pick["y"], "yaw": pick.get("yaw") or 0.0, "label": pick["label"], "length": size[0], "width": size[1]}


def route(g, x, y, yaw, u, k=0.0, follow=False):
    """Như arc, nhưng follow=True thì bám hướng làn của bản đồ: mỗi mét vật bẻ lái về hướng làn tại chỗ nó đang đứng
    (nhiều nhất LANE_TURN), nên qua khúc cua nó đi theo đường cong của làn thay vì đâm thẳng ra khỏi làn.
    Vật đi ngược chiều vẫn bám hình dạng làn. Không có bản đồ, hoặc chỗ đó không thuộc làn nào, thì giữ hướng đang đi."""
    u = np.asarray(u, float)
    if not follow or g.lane is None or not len(u) or u.max() <= 0:
        return arc(x, y, yaw, u, k)
    s = np.arange(0.0, float(u.max()) + 1.0, 1.0)
    P, TH, th = np.empty((len(s), 2)), np.empty(len(s)), float(yaw)
    for i in range(len(s)):
        P[i], TH[i] = (x, y), th
        ly = g.lane(x, y)
        if ly is not None:
            d = (ly - th + math.pi) % (2 * math.pi) - math.pi   # lệch có dấu, trong [-π; π) (core.wrap trả [0; 2π) nên không dùng được ở đây)
            d -= math.copysign(math.pi, d) if abs(d) > math.pi / 2 else 0.0   # đang đi ngược chiều làn: bám theo chiều ngược lại
            if abs(d) < 1.0:   # lệch quá 57° là làn cắt ngang (ngã tư): không rẽ theo
                th += max(-LANE_TURN, min(LANE_TURN, d))
        x, y = x + math.cos(th), y + math.sin(th)
    return np.column_stack([np.interp(u, s, P[:, 0]), np.interp(u, s, P[:, 1])]), np.interp(u, s, TH)


def follows(o) -> bool:
    return o.get("motion", {}).get("type") == "along"


_SIZES: dict = {}   # (id kho, lớp) -> (kho, các hộp của lớp, khoảng cách của từng hộp)


def donor_size(bank, label: str, r: float):
    """Kích thước hộp của vật nguồn cùng lớp gần nhất về khoảng cách: một vật đi qua nhiều frame phải giữ một cỡ hộp."""
    hit = _SIZES.get((id(bank), label))
    if hit is None or hit[0] is not bank:   # giữ chính kho trong ô nhớ nên id không bị dùng lại; kho gộp có hơn chục nghìn mẫu, lọc lại mỗi lần gọi là phí
        if len(_SIZES) >= 256:
            _SIZES.clear()
        same = [d["box"] for d in bank if d["box"]["label"] == label]
        hit = _SIZES[(id(bank), label)] = (bank, same, np.array([math.hypot(q["x"], q["y"]) for q in same]))
    if not hit[1]:
        return None
    q = hit[1][int(np.abs(hit[2] - r).argmin())]
    return [round(q[k], 3) for k in ("length", "width", "height")]


def travel(ds, seq, o) -> float:
    """Quãng đường (m) vật o đi được trong đoạn seq; 0 nếu đứng yên."""
    mo = o.get("motion", {})
    if mo.get("type", "static") == "static" or len(seq) < 2:
        return 0.0
    ts = [ds["frames"][k].get("ts") for k in seq]
    return float(mo["speed"]) * (ts[-1] - ts[0] if all(v is not None for v in ts) else 0.5 * (len(seq) - 1))


def track(ctx, seq, pick, o, tid, pace=1.0) -> dict:
    """Vị trí của một vật ở từng frame của đoạn seq: đứng yên trong hệ toàn cục, đi thẳng đều theo hướng đầu (cross),
    bám làn (along) hoặc rẽ theo cung tròn (turn). pace: hệ số tốc độ riêng của vật này so với bản mô tả.

    Dùng insert.trajectory nên chuyển động của xe mang cảm biến đã được bù. Trả {id frame: vị trí đặt tay}.
    """
    ds, n, a = ctx.ds, len(seq), (pick["x"], pick["y"])
    mo, yaw = o.get("motion", {}), pick.get("yaw")
    base = {k: pick[k] for k in ("label", "free", "pose", "contra") if k in pick}
    base["track"] = tid
    size = None if pick["label"] in mesh.names() else donor_size(ctx.bank, pick["label"], math.hypot(*a))
    if size:
        base["size"] = size
    if mo.get("type", "static") == "static":
        pos = insert.trajectory(ds, seq[0], a, a, n)
        if yaw is not None:   # hướng của vật đứng yên trong từng frame: nhìn một điểm cách tâm 1 m theo hướng đầu
            b = (a[0] + math.cos(yaw), a[1] + math.sin(yaw))
            tip = insert.trajectory(ds, seq[0], b, b, n)
            pos = {k: dict(p, yaw=round(math.atan2(tip[k]["y"] - p["y"], tip[k]["x"] - p["x"]), 3)) for k, p in pos.items()}
        else:
            pos = {k: dict(p, yaw=None) for k, p in pos.items()}
    elif not turn_of(o) and not follows(o):
        dist = travel(ds, seq, o) * pace   # place() đã chọn hướng cho vật di chuyển nên yaw luôn có
        pos = insert.trajectory(ds, seq[0], a, (a[0] + dist * math.cos(yaw), a[1] + dist * math.sin(yaw)), n)
    else:   # bám làn hoặc rẽ: điểm và hướng trên đường đi ở thời điểm của từng frame (hệ frame đầu), rồi đổi về hệ của frame đó
        dist, ts = travel(ds, seq, o) * pace, [ds["frames"][k].get("ts") for k in seq]
        ts = ts if all(v is not None for v in ts) else list(range(n))
        u = np.array([(t - ts[0]) / (ts[-1] - ts[0]) for t in ts]) * dist
        P, TH = route(ctx.g(seq[0]), a[0], a[1], yaw, u, turn_of(o) / dist if dist else 0.0, follows(o))
        pos = {}
        for k, p, th in zip(seq, P, TH):
            q, tip = insert.in_frame(ds, seq[0], k, p), insert.in_frame(ds, seq[0], k, p + [math.cos(th), math.sin(th)])
            pos[k] = dict(q, yaw=round(math.atan2(tip["y"] - q["y"], tip["x"] - q["x"]), 3))
    return {k: {**base, **p} for k, p in pos.items()}


def place_scene(ctx, seq, rng, why):
    """Đặt mọi vật của bản mô tả vào một cảnh (một frame, hoặc một đoạn nhiều frame).

    Trả ({id frame: [vị trí đặt tay]}, None), hoặc (None, lý do bỏ cảnh). Luật giữ: mỗi mục objects phải đạt số tối
    thiểu của nó. Với đoạn nhiều frame, một vật được giữ khi đặt được ở ít nhất nửa số frame và các frame trượt chỉ vì
    bị che khuất (ra ngoài ô ±60 m thì không tính là trượt).
    """
    ds, objects, f0 = ctx.ds, ctx.spec.get("objects", []), seq[0]
    drive = drive_side(ctx.spec, ds["frames"][f0])
    ego = None
    if len(seq) > 1:   # đường đi của xe mang cảm biến trong hệ của frame đầu
        R0, t0 = np.array(ds["frames"][f0]["pose"]["R"]), np.array(ds["frames"][f0]["pose"]["t"])
        ego = np.array([(R0.T @ (np.array(ds["frames"][k]["pose"]["t"]) - t0))[:2] for k in seq])
    first, have = [], ctx.existing   # (chỉ số mục objects, vị trí ở frame đầu); have: vật đã có trong tài liệu, theo frame
    for oi, o in enumerate(objects):
        got = place_all(ctx, f0, o, [*have.get(f0, []), *(p for _, p in first)], rng, why, drive, travel(ds, seq, o) * (1 + PACE), ego, seq)   # kiểm cả quãng của thành viên đi nhanh nhất
        if not got:
            return None, f"không đặt đủ '{o['label']}' ở vùng {o.get('where', {}).get('zone', 'road')}"
        first += [(oi, p) for p in got]
    if len(seq) == 1:
        return {f0: [p for _, p in first]}, None
    base = zlib.crc32(f0.encode()) % 10 ** 6 * 100
    # con đầu của mỗi mục đi đúng tốc độ ghi trong bản mô tả; các con sau lệch tối đa PACE, để cả nhóm không trôi như một khối cứng
    lead = {oi: i for i, (oi, _) in reversed(list(enumerate(first)))}
    pace = [1.0 if lead[oi] == i else float(np.random.default_rng(base + i).uniform(1 - PACE, 1 + PACE)) for i, (oi, _) in enumerate(first)]
    tracks = [(oi, track(ctx, seq, p, objects[oi], base + i, pace[i])) for i, (oi, p) in enumerate(first)]
    seen = lambda p: max(abs(p["x"]), abs(p["y"])) <= VIEW_M
    good, bad = [set() for _ in tracks], [Counter() for _ in tracks]   # frame vật đạt, lý do ở các frame trượt
    for fid in seq:
        idx = [i for i, (_, tr) in enumerate(tracks) if fid in tr and seen(tr[fid])]
        old = have.get(fid, [])
        for i, (ok, w, _) in zip(idx, audit(ctx, fid, [*old, *(tracks[i][1][fid] for i in idx)])[len(old):]):
            p = tracks[i][1][fid]
            if ok and "free" not in p and travel(ds, seq, objects[tracks[i][0]]) and not seated(ctx, fid, box_of(ctx, p)):
                ok, w = False, {"no_ground": 1}   # vật di chuyển: ở frame này LiDAR không thấy đủ mặt đường dưới nó
            good[i].update([fid] if ok else [])
            bad[i].update({} if ok else w)
    keep = [i for i in range(len(tracks)) if 2 * len(good[i]) >= len(seq) and set(bad[i]) <= {"occluded"}]
    for i in set(range(len(tracks))) - set(keep):
        why.update(bad[i] or {"out_of_view": 1})
    for oi, o in enumerate(objects):
        if sum(tracks[i][0] == oi for i in keep) < _span(o.get("count", 1), 1, MAX_PICKS)[0]:
            return None, f"'{o['label']}' không giữ được qua {len(seq)} frame: {dict(sum((bad[i] for i, t in enumerate(tracks) if t[0] == oi), Counter())) or 'ra ngoài tầm'}"
    return {fid: [tracks[i][1][fid] for i in keep if fid in good[i]] for fid in seq}, None   # frame vật bị che hết thì không ghi vật ở frame đó


# ---------------------------------------------------------------- biên dịch
def compile_spec(spec, ds, bank=None, tick=None, gate=None, existing=None) -> dict:
    """Bản mô tả -> {"manual": {id frame: [vị trí đặt tay]}, "weather": tham số, "report": yêu cầu so với thực tế}.

    manual đúng dạng app.start_run nhận ở trường `manual`. Cảnh không đạt số vật tối thiểu thì bỏ và lấy cảnh ứng viên
    kế tiếp, tới khi đủ frames.scenes hoặc hết ứng viên. tick(): gọi sau mỗi cảnh đã thử. gate, existing: xem Ctx.
    """
    errors = validate_spec(spec, ds)
    if errors:
        raise ValueError("Bản mô tả cảnh có lỗi: " + " ".join(errors))
    spec = normalize(spec, ds)
    fs = spec.get("frames", {})
    want, need = int(fs.get("scenes", 30)), fs.get("where", {}).get("min_road_m2")
    objects = spec.get("objects", [])
    need_bank = any(o["label"] not in mesh.names() for o in objects)   # vật từ mô hình 3D không cần kho vật nguồn
    ctx = Ctx(spec, ds, insert.build_bank(ds) if bank is None and need_bank else bank or [], gate, existing)
    cand = candidates(spec, ds)
    manual, dropped, why, scenes, small, fails = {}, [], Counter(), 0, 0, 0
    with _memo_ground(ctx):
        for seq in cand:
            if scenes == want:
                break
            if need is not None and ctx.road_m2(seq[0]) < need:
                small += 1
                continue
            got, reason = place_scene(ctx, seq, np.random.default_rng([ctx.seed, zlib.crc32(seq[0].encode())]), why)
            if tick:
                tick()
            if got is None:
                dropped.append({"frame": seq[0], "why": reason})
                fails += 1
                if fails >= MAX_FAILS * (1 + scenes):   # bản mô tả hiếm (tỉ lệ đặt được thấp) nhưng đã có cảnh đạt thì cho thử lâu hơn
                    break
                continue
            manual.update(got)
            scenes, fails = scenes + 1, 0
    placed = Counter(p["label"] for v in manual.values() for p in v)
    tracks = len({p["track"] for v in manual.values() for p in v if "track" in p})
    # số vật khác nhau: một vật đi qua nhiều frame (cùng track) chỉ tính một lần
    things = Counter(label for label, _ in {(p["label"], p.get("track", (fid, i))) for fid, v in manual.items() for i, p in enumerate(v)})
    notes = []
    if not ds.get("map_root"):
        notes.append("Bộ dữ liệu không có bản đồ: vùng lái được và làn xe là ước lượng hình học.")
    for k in unusable(spec, ds):
        notes.append(f"Bỏ qua điều kiện frames.where.{k}: bộ dữ liệu này không có trường tương ứng cho frame nào.")
    if scenes < want:
        notes.append(f"Xin {want} cảnh, được {scenes}: có {len(cand)} đoạn khớp điều kiện chọn frame"
                     + (f", {small} đoạn thiếu diện tích đường" if small else "") + f", {len(dropped)} đoạn không đặt đủ vật"
                     + (f"; dừng sau {fails} đoạn hỏng liên tiếp" if fails >= MAX_FAILS * (1 + scenes) else "") + ".")
    report = {"scenes_requested": want, "scenes": scenes, "short": want - scenes, "frames": len(manual),
              "candidates": len(cand), "objects_placed": dict(placed), "tracks": tracks,
              "per_scene": {k: round(v / max(1, scenes), 2) for k, v in things.items()},
              "rejects": dict(why), "dropped": dropped[:50], "notes": notes}
    return {"manual": manual, "weather": weather_of(spec), "report": report}


def preview(spec, ds, bank=None, n: int = 3, gate=None, existing=None) -> dict:
    """Biên dịch thử n cảnh đầu. Dùng để xem bản mô tả có đặt được không trước khi chạy cả lô."""
    fs = dict(spec.get("frames", {}))
    return compile_spec(dict(spec, frames=dict(fs, scenes=min(n, int(fs.get("scenes", 30))))), ds, bank, gate=gate, existing=existing)


def run(spec, ds, out: Path, bank=None, tick=None) -> dict:
    """Chạy trọn một bản mô tả ra thư mục out: chèn, thời tiết, chấm. Trả tóm tắt. (app.py có đường riêng qua lô.)"""
    bank = insert.build_bank(ds) if bank is None else bank
    res = compile_spec(spec, ds, bank, tick)
    if not res["manual"]:
        return {"report": res["report"], "summary": None}
    seed, wx = int(spec.get("seed", 42)), dict(res["weather"])
    stats = insert.run(ds, out / "ins", "p1", 0, seed, targets=list(res["manual"]), picks=res["manual"], bank=bank)
    final = out / "ins" / "dataset.json"
    model = wx.pop("model")
    if model != "none":
        weather.apply(load_ds(final), out / "wx", seed, model=model, **wx)
        final = out / "wx" / "dataset.json"
    rows, scenes = validate.check(load_ds(final))
    validate.write_rows(rows, out / "checks.csv")
    (out / "spec.json").write_text(json.dumps(spec, ensure_ascii=False, indent=1))
    return {"report": res["report"], "inserted": stats["inserted"], "summary": validate.summarize(rows, scenes, allow_empty=True),
            "dataset": str(final)}


# ---------------------------------------------------------------- tự kiểm
def demo():
    rng = np.random.default_rng(0)
    xy = rng.uniform(-50, 50, (40000, 2))
    flat = np.column_stack([xy, np.full(len(xy), -1.8), rng.uniform(0, 1, len(xy))]).astype(np.float32)
    jam = np.column_stack([rng.uniform(-3, 3, 6000), rng.uniform(4, 48, 6000), rng.uniform(-1.3, -0.4, 6000), np.ones(6000)])
    scenes = {"flat": flat, "jam": np.vstack([flat, jam]).astype(np.float32)}   # jam: vật cản lấp kín làn trước xe
    core.READERS["demo"] = lambda key, fr: scenes[key.split("/")[0]]
    pose = lambda t: {"R": np.eye(3).tolist(), "t": [0.0, 2.0 * t, 0.0]}   # xe tiến 2 m mỗi frame theo +y
    mk = lambda kind: {"name": "demo", "frames": {f"g{g}f{i}": {"bin": f"demo:{kind}/g{g}f{i:02d}", "dim": 4, "group": f"g{g}", "boxes": [],
                                                              "ts": 0.5 * i, "pose": pose(i), "desc": "city, intersection" if g else "highway"}
                                                  for g in range(3) for i in range(10)}}
    ds, blocked = mk("flat"), mk("jam")
    cow = {"label": "cow", "where": {"zone": "crossing", "range": [8, 25]}}

    # 1.1 kiểm bản mô tả: bản đúng không lỗi; mỗi bản sai đúng một lỗi
    good = {"name": "t", "frames": {"scenes": 2, "length": 4}, "objects": [dict(cow, count=[2, 3], group={"spacing": [1.5, 3.0]},
            motion={"type": "cross", "speed": 1.0})], "weather": {"model": "rain", "rate": 10}}
    assert validate_spec(good, ds) == [] and validate_spec({}, ds) == []
    assert validate_spec({"objects": [dict(cow, label="COW")]}, ds) == [] and normalize({"objects": [{"label": "COW"}]}, ds)["objects"][0]["label"] == "cow"
    for bad in ({"objects": [{"label": "unicorn"}]}, {"objects": [dict(cow, where={"zone": "sky"})]}, {"frames": {"scenes": 200, "length": 4}},
                {"objects": [dict(cow, motion={"type": "cross", "speed": 1})]}, {"weather": {"model": "snow"}}, {"objekts": []}):
        assert len(validate_spec(bad, ds)) == 1, (bad, validate_spec(bad, ds))
    still = {"name": "vf", "frames": {k: {kk: vv for kk, vv in f.items() if kk != "pose"} for k, f in ds["frames"].items()}}
    assert "pose" in validate_spec({"frames": {"length": 2}}, still)[0]
    assert unusable({"frames": {"where": {"desc_any": ["rain"]}}}, {"frames": {"a": {"boxes": []}}}) == ["desc_any"]

    # 1.2 chọn frame: 3 scene × 10 frame, đoạn 4 frame thì mỗi scene cho 2 đoạn; lọc theo desc bỏ scene "highway"
    sel = lambda scenes, **w: select({"frames": {"scenes": scenes, "length": 4, "where": w}}, ds)
    got, short = sel(5)
    assert len(got) == 5 and short == 0 and len({f for s in got for f in s}) == 20
    assert all(int(b[-1]) - int(a[-1]) == 1 and a[:2] == b[:2] for s in got for a, b in zip(s, s[1:]))   # liên tiếp, cùng scene
    assert sel(10)[1] == 4 and len(sel(10, desc_any=["Intersection"])[0]) == 4 and {s[0][:2] for s in got} == {"g0", "g1", "g2"}

    # 1.3 vùng theo nghĩa trên mặt phẳng trống, xe tiến theo +y: làn mình là dải |x| ≤ 1,75 phía trước;
    # đi bên phải thì làn ngược chiều ở bên trái (x < 0), đổi chiều lái thì đổi bên
    ctx = Ctx({}, ds, [])
    g, fwd = ctx.g("g0f0"), forward_yaw(ds)
    ego = cells("ego_lane", g, fwd)
    assert len(ego) and (np.abs(ego[:, 0]) <= LANE_HALF).all() and (ego[:, 1] > 0).all()
    assert (cells("oncoming_lane", g, fwd, drive="right")[:, 0] < -LANE_HALF).all() and (cells("oncoming_lane", g, fwd, drive="left")[:, 0] > LANE_HALF).all()
    assert (cells("crossing", g, fwd, side="left")[:, 0] < 0).all() and (np.hypot(*cells("road", g, fwd, (10, 20)).T) <= 20).all()
    free = cells("anywhere", g, fwd, front=True)
    assert len(free) and (free[:, 1] > 0).all() and (np.abs(free[:, 0]) <= 8).all() and (cells("anywhere", g, fwd)[:, 1] < 0).any()   # ahead: bỏ nửa sau xe
    assert len(cells("roadside", g, fwd, (6, 59))) and forward_yaw(dict(ds, name="vf")) == -math.pi / 2
    # 1.4 hướng: dọc làn = hướng xe; ngược = quay lại; băng ngang từ bên trái thì đi về bên phải (+x)
    same = lambda a, b: abs(insert.signed(a - b)) < 1e-9
    assert same(heading("along", g, 0, 10, fwd), fwd) and same(heading("against", g, 0, 10, fwd), -math.pi / 2)
    assert same(heading("across", g, -5, 10, fwd), 0.0) and same(heading("across", g, 5, 10, fwd), math.pi)
    assert heading("random", g, 0, 10, fwd) is None and default_heading(dict(cow, motion={"type": "cross"})) == "across"

    # 1.5 + 1.6 + 1.8 cảnh tĩnh: một nhóm 4 con bò băng ngang; không cặp nào chồng nhau, mỗi con cách con gần nhất 1,5–3 m
    herd = {"seed": 3, "frames": {"scenes": 2}, "objects": [dict(cow, count=4, heading="across", group={"spacing": [1.5, 3.0]})]}
    res = compile_spec(herd, ds, [])
    assert res["report"]["scenes"] == 2 and res["report"]["objects_placed"] == {"cow": 8} and res["weather"]["model"] == "none"
    for fid, picks in res["manual"].items():
        P = np.array([[p["x"], p["y"]] for p in picks])
        D = np.hypot(*(P[:, None] - P[None]).transpose(2, 0, 1)) + np.eye(4) * 99
        assert (D.min(1) >= 1.5).all() and (D.min(1) <= 3.0).all() and all(ok for ok, _, _ in audit(ctx, fid, picks))
        assert all(set(p) <= {"x", "y", "label", "yaw", "free", "pose", "size", "track", "contra"} and math.isfinite(p["x"] + p["y"]) for p in picks)
    # làn trước xe bị vật cản lấp kín: không còn ô nào, cảnh bị bỏ kèm lý do, báo hụt
    res = compile_spec({"frames": {"scenes": 1}, "objects": [dict(cow, where={"zone": "ego_lane", "range": [6, 40]})]}, blocked, [])
    assert res["manual"] == {} and res["report"]["short"] == 1 and res["report"]["rejects"]["no_cell"] and "cow" in res["report"]["dropped"][0]["why"]
    # lô chỉ thời tiết: frame được chọn, không có vật
    res = compile_spec({"frames": {"scenes": 3}, "weather": {"model": "fog", "v": 80}}, ds, [])
    assert list(res["manual"].values()) == [[], [], []] and res["weather"] == {"model": "fog", "v": 80.0, "rate": 25.0, "p": 0.3, "wet": 1.0, "spray": 0.0,
                                                                                "rings": 2.0, "sector": 30.0, "ghosts": 300.0}

    # 1.7 chuyển động: xe tiến 2 m mỗi frame. Trong hệ toàn cục, con bò đứng yên thì không đổi chỗ;
    # con băng ngang 1 m/giây (0,5 giây mỗi frame) thì đi đều 0,5 m mỗi frame theo một đường thẳng
    def world(spec):
        res = compile_spec(spec, ds, [])
        assert res["report"]["scenes"] == 1 and res["report"]["tracks"] == 1 and len(res["manual"]) == 4, res["report"]
        return np.array([[v[0]["x"], v[0]["y"] + 2.0 * int(k[-1])] for k, v in sorted(res["manual"].items())]), res
    W, res = world({"frames": {"scenes": 1, "length": 4}, "objects": [dict(cow, heading="across")]})
    assert np.abs(W - W[0]).max() < 0.02 and len({v[0]["yaw"] for v in res["manual"].values()}) == 1
    W, _ = world({"frames": {"scenes": 1, "length": 4}, "objects": [dict(cow, motion={"type": "cross", "speed": 1.0})]})
    step = np.diff(W, axis=0)
    assert np.allclose(np.hypot(*step.T), 0.5, atol=0.02) and np.abs(step[:, 1]).max() < 0.02
    # quay đầu 2 m/giây qua 4 frame: cung 3 m, bán kính 3/π; mỗi frame đi 1 m trên cung, hướng đầu xoay đều π/3; luật chiều làn được bỏ
    uturn = {"frames": {"scenes": 1, "length": 4}, "objects": [dict(cow, motion={"type": "turn", "speed": 2.0, "angle": math.pi})]}
    assert validate_spec(uturn, ds) == [] and len(validate_spec({**uturn, "objects": [dict(cow, motion={"type": "turn", "speed": 2.0})]}, ds)) == 1
    W, res = world(uturn)
    yaws = np.unwrap([v[0]["yaw"] for _, v in sorted(res["manual"].items())])
    assert np.allclose(np.diff(yaws), math.pi / 3, atol=0.02) and all(v[0]["contra"] for v in res["manual"].values())
    assert np.allclose(np.hypot(*np.diff(W, axis=0).T), 2 * 3 / math.pi * math.sin(math.pi / 6), atol=0.03)

    # 1.8 bám làn: làn uốn theo đường tròn bán kính 20 m quanh gốc. Vật bám làn giữ bán kính đó và xoay đầu 1 rad sau 20 m;
    # vật đi thẳng thì văng ra ngoài; đi ngược chiều làn vẫn bám theo hình dạng làn
    class Bend:
        lane = staticmethod(lambda x, y: math.atan2(y, x) + math.pi / 2)
    P, TH = route(Bend, 20.0, 0.0, math.pi / 2, np.arange(0.0, 21.0, 5.0), follow=True)
    assert np.abs(np.hypot(*P.T) - 20).max() < 0.6 and abs(TH[-1] - (math.pi / 2 + 1.0)) < 0.1, (P, TH)
    assert np.hypot(*route(Bend, 20.0, 0.0, math.pi / 2, [20.0])[0][0]) > 28
    assert abs(np.hypot(*route(Bend, 20.0, 0.0, -math.pi / 2, [20.0], follow=True)[0][0]) - 20) < 0.6

    # 1.9 mặt đường dưới vật: lưới điểm phẳng 0,5 m trong ô ±10 m. Giữa ô thì đạt; cách mép ô 8 m thì không còn điểm đỡ;
    # mặt dốc 20% thì bị loại (ngưỡng 10%)
    class Flat:
        def __init__(self, slope=0.0):
            xy = np.stack(np.meshgrid(np.arange(-10, 10.1, 0.5), np.arange(-10, 10.1, 0.5)), -1).reshape(-1, 2)
            self.pts, self.slope = np.c_[xy, slope * xy[:, 0]], slope
        road_returns = lambda self, fid, ped=False: (self.pts, cKDTree(self.pts[:, :2]))
        g = lambda self, fid: type("G", (), {"z": staticmethod(lambda x, y: self.slope * np.asarray(x))})
    car = {"x": 0.0, "y": 0.0, "yaw": 0.3, "label": "car", "length": 4.5, "width": 2.0}
    assert seated(Flat(), "f", car) and not seated(Flat(), "f", dict(car, x=18.0)) and not seated(Flat(0.2), "f", car)

    # 4.1 khuất sau vật đỗ: một xe đỗ ở (4; 12); con bò phải đứng trong bóng của nó và chỉ lộ 25–70% số điểm
    car = {"x": 4.0, "y": 12.0, "z": -1.0, "length": 4.5, "width": 1.9, "height": 1.6, "yaw": math.pi / 2, "label": "car", "moving": False}
    body = np.column_stack([rng.uniform(3.05, 4.95, 5000), rng.uniform(9.75, 14.25, 5000), rng.uniform(-1.8, -0.2, 5000), np.ones(5000)])
    scenes["park"] = np.vstack([flat, body]).astype(np.float32)
    park = mk("park")
    for f in park["frames"].values():
        f["boxes"] = [dict(car)]
    hide = {"seed": 1, "frames": {"scenes": 2}, "objects": [dict(cow, where={"zone": "road", "range": [6, 30], "hidden_by": {"label": "car"}})]}
    assert validate_spec(hide, park) == [] and len(validate_spec({"objects": [dict(cow, where={"hidden_by": {"label": "cow"}})]}, park)) == 1
    res, pctx = compile_spec(hide, park, []), Ctx(hide, park, [])
    assert res["report"]["scenes"] == 2, res["report"]
    a0 = math.atan2(12, 4)
    for fid, picks in res["manual"].items():
        (ok, _, seen), = audit(pctx, fid, picks)
        p = picks[0]
        assert ok and 0.25 <= seen <= 0.7, seen
        assert abs(insert.signed(math.atan2(p["y"], p["x"]) - a0)) < 0.25 and math.hypot(p["x"], p["y"]) > math.hypot(4.95, 14.25)
    # vật che nằm ngoài khoảng cách yêu cầu: không còn ô nào trong bóng, lý do no_cover
    res = compile_spec({**hide, "objects": [dict(cow, where={"zone": "road", "range": [25, 40], "hidden_by": {"label": "car"}})]}, park, [])
    assert res["report"]["scenes"] == 0 and res["report"]["rejects"]["no_cover"]
    # 4.2 cạnh vật đỗ: con bò cách mép xe đỗ không quá 3 m; xe ở ngoài khoảng cách yêu cầu thì lý do no_near
    side = {"seed": 1, "frames": {"scenes": 2}, "objects": [dict(cow, where={"zone": "road", "range": [6, 30], "near": {"label": "car", "max_m": 3}})]}
    assert validate_spec(side, park) == [] and len(validate_spec({"objects": [dict(cow, where={"near": {"label": "car", "max_m": 50}})]}, park)) == 1
    res = compile_spec(side, park, [])
    assert res["report"]["scenes"] == 2, res["report"]
    for picks in res["manual"].values():
        lx, ly = picks[0]["y"] - 12.0, picks[0]["x"] - 4.0   # xe quay theo trục y: dài theo y, rộng theo x
        assert math.hypot(max(abs(lx) - 2.25, 0), max(abs(ly) - 0.95, 0)) <= 3.5   # 3 m + dịch ngẫu nhiên ≤ 0,4 m mỗi trục
    res = compile_spec({**side, "objects": [dict(cow, where={"zone": "road", "range": [25, 40], "near": {"label": "car", "max_m": 3}})]}, park, [])
    assert res["report"]["scenes"] == 0 and res["report"]["rejects"]["no_near"]

    # 5 vật đưa vào editor phải hợp lệ. Vật đã có trong tài liệu: đàn mới đặt thêm vào cùng frame không đè lên đàn cũ.
    # Gate của editor: vật gate từ chối thì không được trả về (gate giả ở đây từ chối mọi vật bên trái xe)
    f0, old = next(iter(compile_spec(herd, ds, [])["manual"].items()))
    res = compile_spec(herd, ds, [], existing={f0: old})
    assert len(res["manual"][f0]) == 4 and all(ok for ok, _, _ in audit(ctx, f0, [*old, *res["manual"][f0]]))
    res = compile_spec(herd, ds, [], gate=lambda fid, picks: {i: {"gate": 1} for i, q in enumerate(picks) if q["x"] < 0})
    assert res["report"]["scenes"] == 2 and all(q["x"] >= 0 for v in res["manual"].values() for q in v) and res["report"]["rejects"]["gate"]
    print("scenespec.py: ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ds", type=Path, help="dataset.json nguồn")
    ap.add_argument("--spec", type=Path, help="bản mô tả cảnh (JSON)")
    ap.add_argument("--preview", type=int, metavar="N", help="biên dịch thử N cảnh rồi in kết quả")
    ap.add_argument("--run", type=Path, metavar="THƯ_MỤC", help="chạy cả bản mô tả ra thư mục này")
    a = ap.parse_args()
    if not a.spec:
        demo()
        sys.exit()
    spec, ds = json.loads(a.spec.read_text(encoding="utf-8")), load_ds(a.ds)
    errors = validate_spec(spec, ds)
    if errors:
        sys.exit("\n".join(errors))
    if a.run:
        print(json.dumps(run(spec, ds, a.run), ensure_ascii=False, indent=1))
    else:
        res = preview(spec, ds, n=a.preview or 3)
        for fid, picks in res["manual"].items():
            print(fid, *(f"\n   {p['label']:<12} x={p['x']:>6.1f} y={p['y']:>6.1f} yaw={'-' if p['yaw'] is None else round(math.degrees(p['yaw'])):>4}"
                         + (f" track={p['track']}" if "track" in p else "") for p in picks) or ["\n   (không có vật: chỉ thời tiết)"])
        print(json.dumps({"weather": res["weather"], "report": res["report"]}, ensure_ascii=False, indent=1))
