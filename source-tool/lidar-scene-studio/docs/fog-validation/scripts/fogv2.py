"""fogv2.py — sửa mô hình sương (bản 2), xem ../02_SUA_MO_HINH.md.

Ba cơ chế thêm vào weather.attenuate cho sương, mỗi cái một hằng số toàn cục (không đổi theo cảm biến hay điều kiện):
  FOG_NOISE      ngưỡng phát hiện tăng theo nền sương: điểm mất khi biên độ·e^(−2αR) < 1 + FOG_NOISE·100/V
  FOG_JITTER     biên độ dao động ngẫu nhiên theo từng điểm (log-chuẩn, độ lệch FOG_JITTER): đuôi xa mềm
  FOG_BACKSCATTER bật/tắt việc dời điểm về đỉnh tiếng vọng sương (~4,6 m)

  fit     chọn (FOG_NOISE, FOG_JITTER, FOG_BACKSCATTER) cùng V trên NỬA KHỚP của HDL-64 sương dày, tiêu chí M1 + M2
          (đường tính nhanh, tái hiện đúng quy tắc mất điểm của weather.attenuate với cùng hạt giống)
  apply   sau khi đã ghi hằng số vào weather.py: tính lại nhánh "tool" (weather.py hiện hành) cho mọi frame trời quang,
          ghép vào bản sao feat_*.pkl (nhánh "tool_att" thay bằng tool bản 1 để so) -> report.py chạy như cũ

  python -X utf8 fogv2.py fit --out ../data/v2
  python -X utf8 fogv2.py apply --sensor hdl64 --old D:/stf/feat/feat_hdl64.pkl --out D:/stf/feat_v2/feat_hdl64.pkl
"""
from __future__ import annotations

import argparse
import csv
import itertools
import pickle
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fogval  # noqa: E402
import report  # noqa: E402
import stf  # noqa: E402
import weather  # noqa: E402
from core import Ground, in_box  # noqa: E402

V = [30, 40, 50, 60, 75, 100, 125, 150, 200, 300, 500, 1000]
NOISE = [0, 1, 3, 10, 30, 100, 300]
JITTER = [0, 0.5, 1.0, 1.5]
BACKSCATTER = [0, 1]


def fast(fid):
    """Đặc trưng cho mọi tổ hợp lưới, tái hiện quy tắc mất điểm của attenuate (bỏ qua nhiễu khoảng cách 2 cm)."""
    pts, bx = stf.points(fid, "hdl64"), stf.boxes(fid, "hdl64")
    ground = np.abs(Ground(pts, bx).h) < 0.15
    R = np.maximum(np.linalg.norm(pts[:, :3], axis=1), 1e-6)
    m = weather.margin(pts, ground)
    obj, idx = [], np.full(len(pts), -1)
    for b in bx:
        d = float(np.hypot(b["x"], b["y"]))
        if b["cls"] in fogval.GROUPS and b["lidar_visible"] and d < fogval.OBJ_BINS[-1]:
            idx[in_box(pts[:, :3], b) & (idx < 0)] = len(obj)
            obj.append((fogval.GROUPS[b["cls"]], d))
    obj = np.array(obj, float).reshape(-1, 2)
    res = {}
    for v in V:
        alpha = 3.0 / v
        t = np.exp(-2 * alpha * R)
        Rp, I = weather.fog_profile(alpha)
        ratio = (2 / 3e8) * I.max() * R ** 2 * np.pi * (weather.FOG_BETA_V / v) / weather.FOG_GAMMA / t
        fog = (ratio > 1) & (R > Rp[I.argmax()])
        sel = I >= 0.5 * I.max()
        r_fog = np.random.default_rng(1).choice(Rp[sel], fog.sum(), p=I[sel] / I[sel].sum())
        h_fog = np.histogram(r_fog, fogval.BINS)[0]
        for j in JITTER:
            z = fogval.seed(fid, "v2", v, j).standard_normal(len(pts))
            snr = m * t * (np.exp(j * z) if j else 1)
            for k in NOISE:
                lost = snr < 1 + k * 100 / v
                for bs in BACKSCATTER:
                    keep = ~lost & ~fog if bs else ~lost
                    h = np.histogram(R[keep], fogval.BINS)[0] + (h_fog if bs else 0)
                    cnt = np.bincount(idx[keep & (idx >= 0)], minlength=len(obj))
                    res[("v2", v, k, j, bs)] = (h, np.column_stack([obj, cnt]) if len(obj) else np.zeros((0, 3)))
    return fid, res


def fit(out, procs):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    d = report.load("D:/stf/feat/feat_hdl64.pkl")
    real = report.sets_of(d, "dense", 0)
    clear = [f for f in d["sets"]["clear"] if stf.half(f) == 0]
    with Pool(procs) as pool:
        F = dict(pool.imap(fast, clear, chunksize=2))
    rows = []
    for key in itertools.product(V, NOISE, JITTER, BACKSCATTER):
        s = report.Set(F, clear, ("v2",) + key)
        a, b = report.m1(s, real), report.m2(s, real, d["obj_bins"])[0]
        rows.append({"V": key[0], "FOG_NOISE": key[1], "FOG_JITTER": key[2], "FOG_BACKSCATTER": key[3],
                     "M1": round(a, 4), "M2": round(b, 4), "M1+M2": round(a + b, 4)})
    rows.sort(key=lambda r: r["M1+M2"])
    with open(out / "31_fit_grid.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    base = next(r for r in rows if r["FOG_NOISE"] == 0 and r["FOG_JITTER"] == 0 and r["FOG_BACKSCATTER"] == 1)
    print("bản 1 tốt nhất trên nửa khớp:", base)
    for r in rows[:10]:
        print(r)


def apply(sensor, old, out, procs):
    d = pickle.load(open(old, "rb"))
    with Pool(procs) as pool:
        for cond in [c for c in ("clear", "clearC") if c in d["sets"]]:
            fr = [f for f in d["sets"][cond] if f in d["feat"][cond]]
            for fid, res in pool.imap(_apply_job, [(f, sensor) for f in fr], chunksize=2):
                feat = d["feat"][cond][fid]
                for v in fogval.GRID["tool"]:
                    feat[("tool_att", v)] = feat[("tool", v)]      # tool bản 1, để so
                    feat[("tool", v)] = res[v]
    d["note"] = "tool = weather.py bản 2; tool_att = tool bản 1"
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    pickle.dump(d, open(out, "wb"))
    print("ghi", out)


def _apply_job(arg):
    fid, sensor = arg
    pts, bx = stf.points(fid, sensor), stf.boxes(fid, sensor)
    ground = np.abs(Ground(pts, bx).h) < 0.15
    return fid, {v: fogval.features(fogval.tool_fog(pts, v, fogval.seed(fid, "tool", v), ground), bx)
                 for v in fogval.GRID["tool"]}


# ------------------------------------------------------------ bản 3: chỉnh trên TOÀN BỘ dữ liệu ban ngày (../03_KIEM_TRA_DEM.md)
V3 = V
NOISE3 = [0, 1, 3, 10, 30]
JITTER3 = [0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0]
DROP3 = [0, 0.05, 0.1, 0.15, 0.2, 0.3]     # mất ngẫu nhiên p = min(FOG_DROP·100/V, 0,95)


def fast3(fid):
    pts, bx = stf.points(fid, "hdl64"), stf.boxes(fid, "hdl64")
    ground = np.abs(Ground(pts, bx).h) < 0.15
    R = np.maximum(np.linalg.norm(pts[:, :3], axis=1), 1e-6)
    m = weather.margin(pts, ground)
    obj, idx = [], np.full(len(pts), -1)
    for b in bx:
        d = float(np.hypot(b["x"], b["y"]))
        if b["cls"] in fogval.GROUPS and b["lidar_visible"] and d < fogval.OBJ_BINS[-1]:
            idx[in_box(pts[:, :3], b) & (idx < 0)] = len(obj)
            obj.append((fogval.GROUPS[b["cls"]], d))
    obj = np.array(obj, float).reshape(-1, 2)
    u = fogval.seed(fid, "v3drop").random(len(pts))
    res = {}
    for v in V3:
        t = np.exp(-2 * (3.0 / v) * R)
        for j in JITTER3:
            z = fogval.seed(fid, "v2", v, j).standard_normal(len(pts))
            snr = m * t * (np.exp(j * z) if j else 1)
            for k in NOISE3:
                lost = snr < 1 + k * 100 / v
                for dr in DROP3:
                    keep = ~(lost | (u < min(dr * 100 / v, 0.95)))
                    h = np.histogram(R[keep], fogval.BINS)[0]
                    cnt = np.bincount(idx[keep & (idx >= 0)], minlength=len(obj))
                    res[("v3", v, k, j, dr)] = (h, np.column_stack([obj, cnt]) if len(obj) else np.zeros((0, 3)))
    return fid, res


def fit3(out, procs):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    d = report.load("D:/stf/feat/feat_hdl64.pkl")
    real = report.Set(d["feat"]["dense"], [f for f in d["sets"]["dense"] if f in d["feat"]["dense"]], ("real", 0))
    clear = list(d["sets"]["clear"])
    rows = []
    with Pool(procs) as pool:
        F = dict(pool.imap(fast3, clear, chunksize=2))
    for key in itertools.product(V3, NOISE3, JITTER3, DROP3):
        s = report.Set(F, clear, ("v3",) + key)
        a, b = report.m1(s, real), report.m2(s, real, d["obj_bins"])[0]
        rows.append({"V": key[0], "FOG_NOISE": key[1], "FOG_JITTER": key[2], "FOG_DROP": key[3],
                     "M1": round(a, 4), "M2": round(b, 4), "M1+M2": round(a + b, 4)})
    rows.sort(key=lambda r: r["M1+M2"])
    with open(out / "41_fit_grid_v3_day.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    v2 = next(r for r in rows if r["FOG_NOISE"] == 0 and r["FOG_JITTER"] == 1.5 and r["FOG_DROP"] == 0 and r["V"] == 75)
    print("bản 2 (V75) trên toàn bộ ban ngày:", v2)
    for r in rows[:12]:
        print(r)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fit", "apply", "fit3"])
    ap.add_argument("--sensor", choices=["hdl64", "vlp32"])
    ap.add_argument("--old")
    ap.add_argument("--out", required=True)
    ap.add_argument("--procs", type=int, default=4)
    a = ap.parse_args()
    if a.cmd == "fit3":
        fit3(a.out, a.procs)
    else:
        fit(a.out, a.procs) if a.cmd == "fit" else apply(a.sensor, a.old, a.out, a.procs)
