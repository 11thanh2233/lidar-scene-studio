"""calib_rain.py — so mưa mô phỏng với mưa THẬT của nuScenes để chọn hệ số tắt dần.

Chia frame thành hai nhóm theo mô tả scene (mặc định: có chữ "rain" và không có), cùng thành phố. Với mỗi nhóm đo:
  - số tia có phản hồi mỗi lần quét. File nuScenes luôn có ~34.700 dòng; tia không phản hồi được ghi thành điểm
    sát gốc toạ độ, nên "điểm cách cảm biến ≥ 2,5 m" mới là số phản hồi thật (bỏ cả thân xe thu dữ liệu);
  - số điểm theo khoảng cách (mọi điểm, và riêng điểm mặt đất);
  - số điểm lạ gần cảm biến (2,5–6 m, cao hơn mặt đất, ngoài mọi hộp): dấu vết của hạt mưa;
  - intensity trung vị của mặt đất.
Thống kê tính theo từng scene rồi mới lấy trung bình, để có sai số chuẩn giữa các scene.
Sau đó áp từng cấu hình mô phỏng lên frame khô và đo xem đường cong nào gần mưa thật nhất.

Cường độ mưa thật lúc thu dữ liệu không được ghi lại, nên kết quả là "cấu hình nào giống mưa trong nuScenes nhất",
không phải "α đúng ở X mm/h".

  python3 calib_rain.py --ds data/nusc_tv06.json --out out_rain
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # để chạy được với python3 -I

import argparse
import csv
from collections import defaultdict

import numpy as np

from core import Ground, in_box, load_ds, read_pts
from weather import simulate

BINS = np.arange(0, 75, 5)
SIMS = ([("naive", {"p": p}) for p in (0.1, 0.3)]
        + [("rain", {"rate": 10, "wet": 0.0})]                      # chỉ suy giảm trong không khí, đường khô
        + [("rain", {"rate": r, "wet": 1.0}) for r in (2, 10, 25, 50)]  # thêm mặt đường ướt (wet = 1)
        + [("rain", {"rate": 25, "alpha_scale": a}) for a in (3, 6)]
        + [("rain", {"rate": 10, "rain_model": "goodin", "wet": 0.0})])


def stats(pts, boxes) -> np.ndarray:
    """Vector của một frame: [phản hồi thật, clutter, hist mọi điểm..., hist mặt đất..., intensity mặt đất, tia rỗng]."""
    n_zero = int((np.linalg.norm(pts[:, :3], axis=1) < 0.5).sum())
    pts = pts[np.linalg.norm(pts[:, :3], axis=1) >= 2.5]
    g = Ground(pts, boxes)
    R = np.hypot(pts[:, 0], pts[:, 1])
    ground = np.abs(g.h) < 0.15
    inb = np.zeros(len(pts), bool)
    for b in boxes:
        inb |= in_box(pts, b, 0.3)
    clutter = ((R > 2.5) & (R < 6) & (g.h > 0.3) & (g.h < 3) & ~inb).sum()
    near_ground = ground & (R > 5) & (R < 15)
    inten = np.median(pts[near_ground, 3]) if near_ground.any() else np.nan
    return np.concatenate([[len(pts), clutter], np.histogram(R, BINS)[0], np.histogram(R[ground], BINS)[0], [inten, n_zero]])


def summarize(per_scene: dict) -> tuple[np.ndarray, np.ndarray, int]:
    """Trung bình theo scene, sai số chuẩn giữa các scene, số scene."""
    m = np.array([np.nanmean(v, 0) for v in per_scene.values()])
    return np.nanmean(m, 0), np.nanstd(m, 0) / np.sqrt(len(m)), len(m)


def curve_dist(a, b) -> float:
    """Khoảng cách giữa hai đường cong số điểm theo khoảng cách: trung bình |log tỉ lệ| trên các bin có dữ liệu."""
    ok = (a > 5) & (b > 5)
    return float(np.mean(np.abs(np.log(a[ok] / b[ok]))))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ds", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--match", default="rain", help="chữ trong mô tả scene để xếp vào nhóm thời tiết")
    ap.add_argument("--location", help="chỉ lấy một thành phố (mặc định: thành phố có nhiều scene khớp nhất)")
    ap.add_argument("--sim-every", type=int, default=4, help="mô phỏng trên 1/N số frame khô")
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()
    ds = load_ds(a.ds)
    rng = np.random.default_rng(a.seed)
    wet_of = lambda fr: a.match in fr.get("desc", "").lower()
    if not a.location:
        locs = defaultdict(set)
        for fr in ds["frames"].values():
            if wet_of(fr):
                locs[fr.get("location")].add(fr["group"])
        a.location = max(locs, key=lambda k: len(locs[k]))
    real = {"dry": defaultdict(list), "wet": defaultdict(list)}
    sims = defaultdict(lambda: defaultdict(list))
    n = 0
    for fid, fr in sorted(ds["frames"].items()):
        if fr.get("location") != a.location:
            continue
        pts = read_pts(ds, fr)
        kind = "wet" if wet_of(fr) else "dry"
        real[kind][fr["group"]].append(stats(pts, fr["boxes"]))
        n += 1
        if kind == "dry" and n % a.sim_every == 0:
            for model, kw in SIMS:
                new, _ = simulate(pts, fr["boxes"], model, rng, **kw)
                sims[model + "_" + "_".join(str(v) for v in kw.values())][fr["group"]].append(stats(new, fr["boxes"]))

    dry, dry_se, n_dry = summarize(real["dry"])
    wet, wet_se, n_wet = summarize(real["wet"])
    nb = len(BINS) - 1
    allpts, grd = slice(2, 2 + nb), slice(2 + nb, 2 + 2 * nb)
    rows = []

    def row(name, v, se, k):
        rows.append({"branch": name, "scenes": k, "returns_per_sweep": round(v[0]), "returns_se": round(se[0]),
                     "no_return_rays": round(v[-1]),
                     "clutter_2.5-6m": round(v[1], 1), "clutter_se": round(se[1], 1),
                     "ground_intensity_5-15m": round(v[-2], 2),
                     "dist_all_to_real_wet": round(curve_dist(v[allpts], wet[allpts]), 3),
                     "dist_ground_to_real_wet": round(curve_dist(v[grd], wet[grd]), 3),
                     **{f"all_{BINS[i]}-{BINS[i + 1]}m": round(v[2 + i]) for i in range(nb)},
                     **{f"ground_{BINS[i]}-{BINS[i + 1]}m": round(v[2 + nb + i]) for i in range(nb)}})

    row("real_dry", dry, dry_se, n_dry)
    row("real_wet", wet, wet_se, n_wet)
    for name, per in sims.items():
        row("sim_" + name, *summarize(per))
    a.out.mkdir(parents=True, exist_ok=True)
    with (a.out / "calib_rain.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"{a.location}: {n_wet} scene '{a.match}', {n_dry} scene khô")
    keys = ["branch", "scenes", "returns_per_sweep", "returns_se", "no_return_rays", "clutter_2.5-6m", "clutter_se", "ground_intensity_5-15m",
            "dist_all_to_real_wet", "dist_ground_to_real_wet"]
    for r in rows:
        print(" | ".join(str(r[k]) for k in keys))
    print("tỉ lệ ướt/khô theo khoảng cách (mọi điểm):", np.round(wet[allpts] / np.maximum(dry[allpts], 1), 2).tolist())
    print("tỉ lệ ướt/khô theo khoảng cách (mặt đất): ", np.round(wet[grd] / np.maximum(dry[grd], 1), 2).tolist())
