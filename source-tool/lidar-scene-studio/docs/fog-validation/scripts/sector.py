"""sector.py — số điểm theo khoảng cách, tách theo hướng quanh xe (hệ toạ độ thân xe, 0° = mũi xe).

Phát hiện sau khi xem dữ liệu: VLP-32 mất ~85 % điểm ở cung phía trước (±30°) trong sương dày nhưng giữ ~95 % ở hai bên,
nên mất mát đó không phải do khí quyển (sương đẳng hướng). Script này so sương thật với mô phỏng chỉ ở cung hai bên
(60–150° mỗi phía), cùng bộ frame có kiểm soát của robust.py (ngày, đường khô, ngoại ô/cao tốc, HDL-64 cấu hình C).

  python -X utf8 sector.py --out ../data/sector
"""
from __future__ import annotations

import argparse
import csv
import pickle
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fogval  # noqa: E402
import stf  # noqa: E402
from core import Ground  # noqa: E402

BINS = fogval.BINS
SECT = {"front": (0, 30), "side": (60, 150)}
POSE = {"hdl64": "lidar_hdl64_s3_roof", "vlp32": "lidar_vlp32_roof"}
V = fogval.GRID["tool"]


def hist(p, P):
    b = p[:, :3] @ P[:3, :3].T + P[:3, 3]
    az = np.abs(np.degrees(np.arctan2(b[:, 1], b[:, 0])))
    r = np.linalg.norm(p[:, :3], axis=1)
    return {s: np.histogram(r[(az >= lo) & (az < hi)], BINS)[0] for s, (lo, hi) in SECT.items()}


def job(arg):
    fid, sensor, sim = arg
    P = stf._pose(POSE[sensor])
    p = np.fromfile(stf.DATA / stf.LIDAR[sensor][0] / f"{fid}.bin", np.float32).reshape(-1, 5)[:, :4]
    p = p[np.isfinite(p).all(1)].copy()
    out = {("real", 0): hist(p, P)}
    if sim:
        g = np.abs(Ground(p, stf.boxes(fid, sensor)).h) < 0.15
        for v in V:
            out[("tool", v)] = hist(fogval.tool_fog(p, v, fogval.seed(fid, "tool", v), g), P)
            out[("tool_att", v)] = hist(fogval.tool_fog(p, v, fogval.seed(fid, "att", v), g, False), P)
    return fid, out


def m1(a, b):
    return float(np.mean(np.abs(np.log((a + 0.5) / (b + 0.5)))))


def main(out, nb, procs):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(2)
    fits, tests, curves = [], [], []
    for sensor in ("hdl64", "vlp32"):
        cond = pickle.load(open(f"D:/stf/feat/rob_{sensor}.pkl", "rb"))["cond"]
        fr = [f for f, c in cond.items() if c[0] in ("dense", "clear")]
        with Pool(procs) as pool:
            F = dict(pool.imap(job, [(f, sensor, cond[f][0] == "clear") for f in fr], chunksize=2))
        for sect in SECT:
            def curve(frames, key, w=None):
                return np.average(np.array([F[f][key][sect] for f in frames]), axis=0, weights=w)

            def weights(fog, clear):
                cf = [cond[f][1] for f in fog]
                cc = [cond[f][1] for f in clear]
                k = {x: (cf.count(x) / len(cf)) / max(cc.count(x) / len(cc), 1e-9) for x in ("suburban", "highway")}
                return [k[c] for c in cc]

            fog = {h: [f for f in fr if cond[f][0] == "dense" and stf.half(f) == h] for h in (0, 1)}
            clr = {h: [f for f in fr if cond[f][0] == "clear" and stf.half(f) == h] for h in (0, 1)}
            real0 = curve(fog[0], ("real", 0))
            w0 = weights(fog[0], clr[0])
            best = {a: min(V, key=lambda v: m1(curve(clr[0], (a, v), w0), real0)) for a in ("tool", "tool_att")}
            for a, v in best.items():
                fits.append({"sensor": sensor, "sector": sect, "arm": a, "V_fit": v, "n_fog": len(fog[0]), "n_clear": len(clr[0])})
            arms = {"none": ("real", 0), "tool": ("tool", best["tool"]), "tool_att": ("tool_att", best["tool_att"])}

            def score(fg, cl):
                w = weights(fg, cl)
                r = curve(fg, ("real", 0))
                return {a: m1(curve(cl, k, w), r) for a, k in arms.items()}

            pt = score(fog[1], clr[1])
            seqs = {h: np.array([stf.seq(f) for f in x]) for h, x in (("f", fog[1]), ("c", clr[1]))}
            bs = []
            for _ in range(nb):
                pick = lambda fr_, s: [f for q in rng.choice(np.unique(s), len(np.unique(s))) for f in np.array(fr_)[s == q]]
                bs.append(score(pick(fog[1], seqs["f"]), pick(clr[1], seqs["c"])))
            for a in arms:
                d = np.array([b["none"] - b[a] for b in bs])
                tests.append({"sensor": sensor, "sector": sect, "arm": a, "V": arms[a][1], "M1": round(pt[a], 4),
                              "none_minus_arm_ci": "%.3f–%.3f" % tuple(np.percentile(d, [2.5, 97.5])),
                              "n_fog": len(fog[1]), "n_clear": len(clr[1])})
            w1 = weights(fog[1], clr[1])
            for name, c in [("real_fog", curve(fog[1], ("real", 0))), ("clear", curve(clr[1], ("real", 0), w1)),
                            ("tool", curve(clr[1], arms["tool"], w1)), ("tool_att", curve(clr[1], arms["tool_att"], w1))]:
                curves.append({"sensor": sensor, "sector": sect, "curve": name,
                               **{f"{BINS[i]:g}-{BINS[i + 1]:g}": round(float(x), 1) for i, x in enumerate(c)}})
            print(sensor, sect, best, {a: round(x, 3) for a, x in pt.items()}, flush=True)
    for name, rs in (("21_sector_fit.csv", fits), ("22_sector_test.csv", tests), ("23_sector_curves.csv", curves)):
        with open(out / name, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, list(rs[0]))
            w.writeheader()
            w.writerows(rs)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--nb", type=int, default=1000)
    ap.add_argument("--procs", type=int, default=4)
    a = ap.parse_args()
    main(a.out, a.nb, a.procs)
