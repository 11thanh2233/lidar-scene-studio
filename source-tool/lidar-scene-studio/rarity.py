"""rarity.py — vật chèn có hiếm thật không, đo bằng số chứ không bằng tên cảnh.

Chia mọi vật thành ô: lớp × khoảng cách × hướng so với làn × mức lộ × tư thế. Tần suất của một ô trong dữ liệu thật cho
biết ô đó hiếm tới đâu. "Hiếm" = ô chiếm dưới --rare (mặc định 0,1%) số vật thật, kể cả ô dữ liệu thật không có vật nào.
Rồi đếm vật chèn rơi vào ô hiếm; có checks.csv thì chỉ tính vật thuộc scene hợp lệ (không mã E nào).

  python3 -I rarity.py --real data/nusc_plus.json --gen runs/<lô>/ins/dataset.json --checks runs/<lô>/checks.csv
  python3 rarity.py   # tự kiểm

Giới hạn: mức lộ của vật thật là visibility của nuScenes (đo trên 6 camera), của vật chèn là phần điểm LiDAR còn thấy
sau che khuất: cùng thang 4 mức nhưng khác cảm biến. Hướng làn tính thô như core.wrong_way (đầu -> cuối đường tâm làn).
Không có bản đồ thì cột hướng là "?" cho mọi vật.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # để chạy được với python3 -I

import argparse
import csv
import math
from collections import Counter

import numpy as np

from core import _abs, load_ds

RANGES = (0, 10, 20, 30, 40)
VIS = ("0-40%", "40-60%", "60-80%", "80-100%")
DIMS = ("lớp", "khoảng cách", "hướng so với làn", "mức lộ", "tư thế")


def lane_yaws(ds, fr, xy):
    """Hướng làn (hệ cảm biến) tại các điểm xy (n×2): NaN = không thuộc làn nào; None = không có bản đồ.
    Cùng kết quả với maps.lane_yaw (làn đầu tiên chứa điểm) nhưng duyệt danh sách làn một lần cho cả frame."""
    if not (ds.get("map_root") and fr.get("pose") and fr.get("location")):
        return None
    import maps
    from matplotlib.path import Path as Poly
    out, g, R = np.full(len(xy), np.nan), maps.to_global(fr["pose"], np.asarray(xy, float).reshape(-1, 2)), np.array(fr["pose"]["R"])
    for ext, _, pmin, pmax, yaw in maps.load(str(_abs(ds, ds["map_root"])), fr["location"])["lane"]:
        m = np.isnan(out) & (g >= pmin).all(1) & (g <= pmax).all(1)
        if m.any():
            m[m] = Poly(ext).contains_points(g[m])
            d = R.T @ [math.cos(yaw), math.sin(yaw), 0.0]   # toàn cục -> cảm biến
            out[m] = math.atan2(d[1], d[0])
    return out


def cell(b: dict, ly) -> tuple:
    """Ô của một hộp. ly: hướng làn tại tâm hộp (NaN = ngoài làn, None = không có bản đồ)."""
    r = math.hypot(b["x"], b["y"])
    k = sum(r >= v for v in RANGES) - 1
    rk = f"{RANGES[k]}-{RANGES[k + 1]}m" if k + 1 < len(RANGES) else f">{RANGES[-1]}m"
    if ly is None:
        hd = "?"
    elif math.isnan(ly):
        hd = "ngoài làn"
    else:
        d = abs((b["yaw"] - ly + math.pi) % (2 * math.pi) - math.pi)
        hd = "dọc làn" if d < math.pi / 4 else "ngược làn" if d > 3 * math.pi / 4 else "cắt ngang"
    if b.get("synthetic"):
        s = b.get("seen")
        vis = "?" if s is None else VIS[(s >= 0.4) + (s >= 0.6) + (s >= 0.8)]
    else:
        vis = VIS[b["vis"] - 1] if b.get("vis") in (1, 2, 3, 4) else "?"
    return (str(b["label"]).lower(), rk, hd, vis, b.get("pose") or "đứng")


def valid_objects(checks: Path) -> set:
    """(scene, idx) của mọi vật chèn thuộc scene không có mã E nào."""
    rows = list(csv.DictReader(checks.open(encoding="utf-8")))
    bad = {r["scene"] for r in rows if any(c.startswith("E") for c in r["codes"].split())}
    return {(r["scene"], int(r["idx"])) for r in rows if r["scene"] not in bad}


def tally(ds, synthetic: bool, keep: set | None = None) -> Counter:
    c = Counter()
    for fid, fr in ds["frames"].items():
        if not synthetic and fr.get("source", "real") != "real":
            continue
        take = [b for i, b in enumerate(fr["boxes"]) if bool(b.get("synthetic")) == synthetic and (keep is None or (fid, i) in keep)]
        if take:
            ly = lane_yaws(ds, fr, [(b["x"], b["y"]) for b in take])
            for j, b in enumerate(take):
                c[cell(b, None if ly is None else float(ly[j]))] += 1
    return c


def summary(real: Counter, gen: Counter, rare: float = 0.001) -> dict:
    n_real, n_gen = sum(real.values()), sum(gen.values())
    hit = lambda c, k: real[k] < rare * n_real
    in_rare = lambda c: sum(v for k, v in c.items() if hit(c, k))
    pct = lambda k, n: round(100 * k / n, 1) if n else 0.0
    return {"real_objects": n_real, "gen_objects": n_gen, "rare_threshold": rare,
            "real_in_rare_pct": pct(in_rare(real), n_real), "gen_in_rare_pct": pct(in_rare(gen), n_gen),
            "gen_unseen_pct": pct(sum(v for k, v in gen.items() if real[k] == 0), n_gen),
            "rare_cells_filled": sum(hit(gen, k) for k in gen), "cells_filled": len(gen)}


def no_class(c: Counter) -> Counter:
    """Bỏ cột lớp: chỉ còn tình huống (khoảng cách, hướng, lộ, tư thế). Lớp mới (trâu) luôn "hiếm" ở bảng đủ cột;
    bảng này cho biết tình huống của nó có hiếm không."""
    out = Counter()
    for k, v in c.items():
        out[k[1:]] += v
    return out


def markdown(real: Counter, gen: Counter, rare: float = 0.001, top: int = 15) -> str:
    s, n_real, n_gen = summary(real, gen, rare), sum(real.values()), sum(gen.values())
    t = summary(no_class(real), no_class(gen), rare)
    out = [f"# Độ hiếm của vật chèn\n",
           f"Ô hiếm = ô chiếm dưới {rare:.1%} số vật thật ({rare * n_real:.0f} vật), kể cả ô dữ liệu thật không có.\n",
           "| | Dữ liệu thật | Vật chèn | Vật chèn, bỏ cột lớp |", "|---|---|---|---|",
           f"| Số vật | {n_real} | {n_gen} | {n_gen} |",
           f"| Nằm trong ô hiếm | {s['real_in_rare_pct']}% | {s['gen_in_rare_pct']}% | {t['gen_in_rare_pct']}% |",
           f"| Nằm trong ô dữ liệu thật không có | 0% | {s['gen_unseen_pct']}% | {t['gen_unseen_pct']}% |",
           f"| Số ô có vật (ô hiếm) | {len(real)} | {s['cells_filled']} ({s['rare_cells_filled']}) | {t['cells_filled']} ({t['rare_cells_filled']}) |\n",
           f"Dữ liệu thật, bỏ cột lớp: {t['real_in_rare_pct']}% số vật nằm trong ô hiếm.\n"]
    for d, name in enumerate(DIMS):
        mr, mg = Counter(), Counter()
        for k, v in real.items():
            mr[k[d]] += v
        for k, v in gen.items():
            mg[k[d]] += v
        keys = sorted(set(mr) | set(mg), key=lambda k: -(mg[k] / max(n_gen, 1) + mr[k] / max(n_real, 1)))[:12]
        out += [f"**Theo {name}** (% số vật)\n", "| | " + " | ".join(keys) + " |", "|---" * (len(keys) + 1) + "|",
                "| Thật | " + " | ".join(f"{100 * mr[k] / max(n_real, 1):.1f}" for k in keys) + " |",
                "| Chèn | " + " | ".join(f"{100 * mg[k] / max(n_gen, 1):.1f}" for k in keys) + " |\n"]
    out += [f"**{top} ô đông vật chèn nhất**\n", "| Ô (lớp, khoảng cách, hướng, lộ, tư thế) | Vật chèn | Vật thật | Hiếm |", "|---|---|---|---|"]
    for k, v in gen.most_common(top):
        out.append(f"| {', '.join(k)} | {v} | {real[k]} | {'có' if real[k] < rare * n_real else ''} |")
    return "\n".join(out) + "\n"


def demo():
    car = lambda x, y, yaw, **kw: dict(x=x, y=y, yaw=yaw, label="car", **kw)
    assert cell(car(5, 0, 0.1, vis=4), 0.0) == ("car", "0-10m", "dọc làn", "80-100%", "đứng")
    assert cell(car(25, 0, math.pi, vis=1), 0.0)[1:4] == ("20-30m", "ngược làn", "0-40%")
    assert cell(car(0, 50, 0, synthetic=True, seen=0.5, pose="side"), math.nan)[1:] == (">40m", "ngoài làn", "40-60%", "side")
    assert cell(car(0, 3, 1.6), None)[2:4] == ("?", "?")
    real = Counter({("car", "0-10m", "dọc làn", "80-100%", "đứng"): 999, ("car", "20-30m", "ngược làn", "0-40%", "đứng"): 1})
    gen = Counter({("car", "20-30m", "ngược làn", "0-40%", "đứng"): 3, ("buffalo", "10-20m", "cắt ngang", "80-100%", "đứng"): 1})
    s = summary(real, gen, 0.01)
    assert (s["real_in_rare_pct"], s["gen_in_rare_pct"], s["gen_unseen_pct"], s["rare_cells_filled"]) == (0.1, 100.0, 25.0, 2)
    assert "buffalo" in markdown(real, gen, 0.01)
    print("rarity.py: ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--real", type=Path, help="dataset.json thật (mốc tần suất)")
    ap.add_argument("--gen", type=Path, help="dataset.json có vật chèn (đầu ra của insert.py / lô)")
    ap.add_argument("--checks", type=Path, help="checks.csv của lô: chỉ tính vật thuộc scene hợp lệ")
    ap.add_argument("--rare", type=float, default=0.001, help="ngưỡng hiếm: tỉ lệ số vật thật trong ô")
    ap.add_argument("--out", type=Path, help="ghi bảng markdown ra file")
    a = ap.parse_args()
    if not (a.real and a.gen):
        demo()
        sys.exit()
    md = markdown(tally(load_ds(a.real), False), tally(load_ds(a.gen), True, valid_objects(a.checks) if a.checks else None), a.rare)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(md, encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    print(md)
