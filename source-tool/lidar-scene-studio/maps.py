"""maps.py — vùng lái được, vỉa hè và hướng làn từ nuScenes map expansion, đưa về lưới 1 m quanh cảm biến.

Đọc thẳng expansion/<location>.json (không cần devkit, không cần shapely). Bản đồ chính xác cỡ 10 cm nhưng
không có độ cao, nên chỉ trả lời "ở đâu là đường", còn "mặt đường cao bao nhiêu" vẫn lấy từ điểm LiDAR.
"""
from __future__ import annotations

import hashlib
import json
import math
from functools import lru_cache
from itertools import groupby
from pathlib import Path

import numpy as np
from matplotlib.path import Path as Poly

SENSOR_H = 1.84  # LIDAR_TOP cao hơn mặt đường khoảng này (m)
CACHE = Path(__file__).resolve().parent / "data" / "mapcache"


@lru_cache(maxsize=4)
def load(root: str, location: str) -> dict:
    m = json.loads((Path(root) / "expansion" / f"{location}.json").read_text())
    node = {n["token"]: (n["x"], n["y"]) for n in m["node"]}
    poly = {p["token"]: p for p in m["polygon"]}

    def rings(tok):
        p = poly[tok]
        ext = np.array([node[t] for t in p["exterior_node_tokens"]])
        holes = [np.array([node[t] for t in h["node_tokens"]]) for h in p.get("holes", [])]
        return ext, holes, ext.min(0), ext.max(0)

    lanes = []
    for ln in m["lane"]:  # hướng làn = từ điểm đầu tới điểm cuối của đường tâm làn
        arcs = m.get("arcline_path_3", {}).get(ln["token"])
        if arcs:
            (x0, y0, _), (x1, y1, _) = arcs[0]["start_pose"], arcs[-1]["end_pose"]
            lanes.append((*rings(ln["polygon_token"]), math.atan2(y1 - y0, x1 - x0)))
    line = {x["token"]: np.array([node[t] for t in x["node_tokens"]]) for x in m["line"]}
    marks = {"road_divider": [line[d["line_token"]] for d in m["road_divider"]],   # dải phân cách giữa hai chiều
             "lane_divider": [line[d["line_token"]] for d in m["lane_divider"]],   # vạch chia làn
             "crossing": [rings(d["polygon_token"])[0] for d in m["ped_crossing"]]}  # vạch qua đường
    # Vạch chia làn cắt theo kiểu sơn: mỗi nút của đường ghi kiểu của đoạn bắt đầu từ nó (nút cuối có bản đồ ghi, có bản đồ không).
    # NIL là đoạn không sơn (qua giao lộ), bỏ. Dùng cho màn "Cảnh 3D".
    toks, paint = {x["token"]: x["node_tokens"] for x in m["line"]}, []
    for d in m["lane_divider"]:
        kind, i = {s["node_token"]: s["segment_type"] for s in d["lane_divider_segments"]}, 0
        for k, run in groupby(kind.get(t, "NIL") for t in toks[d["line_token"]][:-1]):
            n = len(list(run))
            if k != "NIL":
                paint.append((k, line[d["line_token"]][i:i + n + 1]))
            i += n
    return {"marks": marks, "paint": paint, "road": [rings(t) for d in m["drivable_area"] for t in d["polygon_tokens"]],
            "walk": [rings(d["polygon_token"]) for k in ("walkway", "ped_crossing") for d in m[k]],
            "lane": lanes}


@lru_cache(maxsize=16)
def _index(root: str, location: str, layer: str):
    """Một lớp đa giác của bản đồ kèm hộp bao xếp thành mảng và đường viền dựng sẵn: mỗi lần tra chỉ lọc hộp bao bằng
    một phép numpy rồi xét vài đa giác trúng, thay vì vòng lặp Python qua cả nghìn đa giác."""
    polys = load(root, location)[layer]
    lo = np.array([p[2] for p in polys], float).reshape(-1, 2)
    hi = np.array([p[3] for p in polys], float).reshape(-1, 2)
    return polys, lo, hi, [(Poly(p[0]), [Poly(h) for h in p[1]]) for p in polys]


def _inside(root, location, layer, G):
    polys, pmin, pmax, paths = _index(root, location, layer)
    out = np.zeros(len(G), bool)
    lo, hi = G.min(0), G.max(0)
    for i in np.flatnonzero((pmax >= lo).all(1) & (pmin <= hi).all(1)):
        ext, holes = paths[i]
        m = ext.contains_points(G)
        for h in holes:
            m &= ~h.contains_points(G)
        out |= m
    return out


def marks(root: str, location: str, pose: dict, r: float = 62.0) -> dict:
    """Vạch kẻ của bản đồ quanh xe, trong hệ cảm biến: {loại: [đường gấp khúc [[x, y], ...]]}, để vẽ khung 3D."""
    R, t = np.array(pose["R"]), np.array(pose["t"])
    out = {}
    for kind, lines in load(root, location)["marks"].items():
        out[kind] = []
        for g in lines:
            if (np.abs(g - t[:2]).max(1) > r + 30).all():
                continue
            p = (np.column_stack([g, np.full(len(g), t[2] - SENSOR_H)]) - t) @ R   # toàn cục -> cảm biến, điểm nằm trên mặt đường
            if (np.abs(p[:, :2]).max(1) < r).any():
                out[kind].append(np.round(p[:, :2], 2).tolist())
    return out


def to_global(pose: dict, xy: np.ndarray) -> np.ndarray:
    """Điểm trên mặt đường trong hệ cảm biến -> toạ độ bản đồ (x, y)."""
    P = np.column_stack([xy, np.full(len(xy), -SENSOR_H)])
    return (P @ np.array(pose["R"]).T + np.array(pose["t"]))[:, :2]


def masks(root: str, location: str, pose: dict, r: float = 60.0, c: float = 1.0):
    """Trả (road, walk): hai lưới bool cùng chỉ số với Ground (ô [i, j] có tâm x = (i + .5)c − r, y = (j + .5)c − r).

    road = drivable_area; walk = road ∪ walkway ∪ ped_crossing (chỗ người đi bộ được đứng).
    """
    # Tra đa giác tốn ~0,27 s mỗi frame nên lưu kết quả ra đĩa; khoá = vị trí + tư thế + kích thước lưới.
    key = hashlib.sha1(json.dumps([location, pose, r, c]).encode()).hexdigest()[:20]
    cache = CACHE / f"{key}.npy"
    if cache.exists():
        both = np.load(cache)
        return both[0], both[1]
    n = int(2 * r / c)
    ax = (np.arange(n) + 0.5) * c - r
    X, Y = np.meshgrid(ax, ax, indexing="ij")
    G = to_global(pose, np.column_stack([X.ravel(), Y.ravel()]))
    road = _inside(root, location, "road", G).reshape(n, n)
    walk = road | _inside(root, location, "walk", G).reshape(n, n)
    CACHE.mkdir(parents=True, exist_ok=True)
    np.save(cache, np.stack([road, walk]))
    return road, walk


def contains(root: str, location: str, pose: dict, xy: np.ndarray, ped: bool) -> np.ndarray:
    """Tra CHÍNH XÁC từng điểm (hệ cảm biến) có nằm trong vùng lái được không; ped=True thì tính cả vỉa hè, vạch qua đường.

    Lưới 1 m của masks() quá thô cho xe đỗ sát lề: góc xe cách mép đường < 0,5 m bị rơi sang ô ngoài đường.
    """
    G = to_global(pose, xy)
    return _inside(root, location, "road", G) | (_inside(root, location, "walk", G) if ped else False)


def lane_yaw(root: str, location: str, pose: dict, x: float, y: float):
    """Hướng làn (rad, trong hệ cảm biến) tại điểm (x, y), hoặc None nếu điểm không nằm trong làn nào."""
    g = to_global(pose, np.array([[x, y]]))
    R = np.array(pose["R"])
    polys, pmin, pmax, paths = _index(root, location, "lane")
    for i in np.flatnonzero((g[0] >= pmin).all(1) & (g[0] <= pmax).all(1)):   # theo thứ tự danh sách: làn đầu tiên chứa điểm
        if not paths[i][0].contains_points(g)[0]:
            continue
        yaw = polys[i][4]
        d = R.T @ np.array([math.cos(yaw), math.sin(yaw), 0.0])  # toàn cục -> cảm biến
        return math.atan2(d[1], d[0])
    return None
