"""fogval.py — đo sương thật (Seeing Through Fog) và sương mô phỏng trên frame trời quang, ghi đặc trưng từng frame.

  python -X utf8 fogval.py measure --sensor hdl64 --out ../data/feat_hdl64.pkl
  python -X utf8 fogval.py measure --sensor vlp32 --out ../data/feat_vlp32.pkl
  python -X utf8 fogval.py check   --sensor hdl64      # nhánh "tool" ở đây cho đúng kết quả weather.simulate

Thiết kế và tiêu chí: ../00_TIEU_CHI.md, ../01_DIEU_CHINH.md. Phân tích: report.py.
"""
from __future__ import annotations

import argparse
import pickle
import sys
import zlib
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[2]))   # thư mục tool: weather.py, core.py

import stf  # noqa: E402
import weather  # noqa: E402
from core import Ground, in_box  # noqa: E402

BINS = np.array([0, 3, 5, 7.5, 10, 15, 20, 25, 30, 40, 50, 60, 80])
OBJ_BINS = np.array([0, 10, 20, 30, 50])
GROUPS = {"PassengerCar": 0, "Pedestrian": 1}
GRID = {
    "tool": [15, 20, 25, 30, 40, 50, 60, 75, 100, 125, 150, 200, 300, 500, 1000],          # V (m)
    "tool_att": [15, 20, 25, 30, 40, 50, 60, 75, 100, 125, 150, 200, 300, 500, 1000],      # V (m), β = 0
    "stf": [0.005, 0.01, 0.015, 0.02, 0.03, 0.04, 0.05, 0.06, 0.08, 0.1, 0.15, 0.2],       # β (1/m)
    "naive": [round(0.05 * k, 2) for k in range(1, 17)],                                    # p
}
CLEAR_PER_HALF = 450


def config_c(fid: str) -> bool:
    """HDL-64 ghi theo cấu hình C (không có điểm giả ở 1–1,5 m); xem 01_DIEU_CHINH.md."""
    p = np.fromfile(stf.DATA / stf.LIDAR["hdl64"][0] / f"{fid}.bin", np.float32).reshape(-1, 5)
    r = np.linalg.norm(p[:, :3], axis=1)
    return int(((r > 1) & (r < 1.5)).sum()) < 100


# ------------------------------------------------------------ mô hình sương của STF (lidar_foggification.py, numpy)
class BetaRandom:
    """Chép BetaRadomization của STF: β thay đổi nhẹ theo góc và độ cao (tổng vài sóng sin)."""

    def __init__(self, beta, rng):
        self.beta = beta
        na = rng.integers(6, 10)
        self.fa = rng.integers(1, 2, na)          # randint(1, mhf=2) như gốc: luôn 1
        self.fh = rng.integers(0, 5, na)
        self.oa = rng.uniform(0, 2 * np.pi, na) + self.fa * 10 / 10     # propagate_in_time(10) như main() gốc
        self.oh = rng.uniform(0, 2 * np.pi, na) + self.fh * 10 / 10
        self.Aa = rng.uniform(0, 0.1 / na / 2, na)
        self.Ah = rng.uniform(0, 0.1 / na / 2, na)

    def get(self, x, y, z):
        a = np.tan(y / np.where(x == 0, 1e-4, x))
        out = np.full(len(x), self.beta, float)
        for fa, fh, oa, oh, Aa, Ah in zip(self.fa, self.fh, self.oa, self.oh, self.Aa, self.Ah):
            out += np.abs(Aa * np.sin(fa * a + oa) / fa + Ah * np.sin(fa * a + fh * z + oh))
        return out


def stf_fog(pts, beta, rng, n=0.04, g=0.45, dmin=2.0, frac=0.05):
    """haze_point_cloud của STF, hằng số VelodyneHDLS3D, intensity chia 255 như main() gốc."""
    p = pts.copy()
    p[:, 3] /= 255
    d = np.linalg.norm(p[:, :3], axis=1)
    keep = d > dmin
    p, d = p[keep], d[keep]
    b = BetaRandom(beta, rng).get(p[:, 0], p[:, 1], p[:, 2])
    dmax = -np.log(n / (p[:, 3] + g)) / (2 * b)
    dnew = -np.log(1 - 0.5) / b
    lost = rng.uniform(0, 1, len(p)) < 1 - np.exp(-b * dmax)
    cloud = (dnew < d) & ~lost
    rand = ~cloud & ~lost
    stable = d < dmax
    old = p[stable].copy()
    old[:, 3] *= np.exp(-b[stable] * d[stable])
    ci = np.flatnonzero((dmax < d) & cloud)
    cs = p[ci].copy()
    cs[:, :3] *= (dnew[ci] / d[ci])[:, None]
    cs[:, 3] *= np.exp(-b[ci] * dnew[ci])
    ri = np.flatnonzero(rand)
    drand = rng.uniform(0, np.minimum(dmax, d)[ri])
    k = drand > dmin
    drand, ri = drand[k], ri[k]
    sub = rng.choice(len(ri), int(frac * len(ri)), replace=False)
    drand, ri = drand[sub], ri[sub]
    rs = p[ri].copy()
    rs[:, :3] *= (drand / d[ri])[:, None]
    rs[:, 3] *= np.exp(-b[ri] * drand)
    out = np.vstack([old, cs, rs])
    out[:, 3] *= 255
    return out


# ------------------------------------------------------------ mô hình của tool (y như weather.simulate, model="fog"; bản 1 ở commit 5ac05ea)
def tool_fog(pts, v, rng, ground, backscatter=True):
    alpha = 3.0 / v
    beta = weather.FOG_BETA_V / v if backscatter and weather.FOG_BACKSCATTER else 0.0
    return weather.attenuate(pts, alpha, rng, ground, beta=beta, jitter=weather.FOG_JITTER,
                             floor=1 + weather.FOG_NOISE * 100 / v, drop=min(weather.FOG_DROP * 100 / v, 0.95))


def naive(pts, p, rng):
    out = pts[rng.random(len(pts)) >= p].copy()
    out[:, :3] += rng.normal(0, 0.02, (len(out), 3))
    return out


# ------------------------------------------------------------ đặc trưng
def features(pts, bx):
    r = np.linalg.norm(pts[:, :3], axis=1)
    hist = np.histogram(r, BINS)[0]
    obj = []
    for b in bx:
        d = float(np.hypot(b["x"], b["y"]))
        if b["cls"] in GROUPS and b["lidar_visible"] and d < OBJ_BINS[-1]:
            obj.append((GROUPS[b["cls"]], d, int(in_box(pts[:, :3], b).sum())))
    return hist, np.array(obj, float).reshape(-1, 3)


def seed(*k) -> np.random.Generator:
    return np.random.default_rng(zlib.crc32("|".join(map(str, k)).encode()))


def job(arg):
    fid, sensor, simulate = arg
    pts, bx = stf.points(fid, sensor), stf.boxes(fid, sensor)
    res = {("real", 0): features(pts, bx)}
    if simulate:
        ground = np.abs(Ground(pts, bx).h) < 0.15
        for v in GRID["tool"]:
            res[("tool", v)] = features(tool_fog(pts, v, seed(fid, "tool", v), ground), bx)
            res[("tool_att", v)] = features(tool_fog(pts, v, seed(fid, "att", v), ground, False), bx)
        for b in GRID["stf"]:
            res[("stf", b)] = features(stf_fog(pts, b, seed(fid, "stf", b)), bx)
        for p in GRID["naive"]:
            res[("naive", p)] = features(naive(pts, p, seed(fid, "naive", p)), bx)
    return fid, res


def sample(fids, k):
    out = []
    for h in (0, 1):
        f = [x for x in fids if stf.half(x) == h]
        step = max(1, len(f) // k)
        out += f[::step][:k]
    return out


def measure(sensor, out, procs):
    sets = {}
    hdl_c = {}
    with Pool(procs) as pool:
        for cond in ("dense", "light", "clear", "dense_night", "light_night", "clear_night"):
            f = stf.frames(cond, "hdl64")
            for fid, c in zip(f, pool.map(config_c, f, chunksize=16)):
                hdl_c[fid] = c
        for cond in ("dense", "light", "dense_night", "light_night", "clear_night"):
            f = stf.frames(cond, sensor)
            if sensor == "hdl64":
                f = [x for x in f if hdl_c.get(x)]
            sets[cond] = f
        clear = stf.frames("clear", sensor)
        if sensor == "hdl64":
            clear = [x for x in clear if hdl_c.get(x)]
        sets["clear"] = sample(clear, CLEAR_PER_HALF)
        if sensor == "vlp32":   # phân tích độ nhạy: trời quang chỉ ở các ngày cấu hình C của HDL-64
            sets["clearC"] = sample([x for x in clear if hdl_c.get(x)], CLEAR_PER_HALF)
        feat = {}
        for cond, f in sets.items():
            simulate = cond in ("clear", "clearC")
            print(cond, len(f), "frame", "(mô phỏng)" if simulate else "", flush=True)
            for i, (fid, res) in enumerate(pool.imap(job, [(x, sensor, simulate) for x in f], chunksize=2)):
                feat.setdefault(cond, {})[fid] = res
                if simulate and i % 50 == 0:
                    print(f"  {i}/{len(f)}", flush=True)
    pickle.dump({"sensor": sensor, "sets": sets, "hdl_config_c": hdl_c, "feat": feat, "bins": BINS,
                 "obj_bins": OBJ_BINS, "grid": GRID}, open(out, "wb"))
    print("ghi", out)


def check(sensor):
    """Nhánh tool ở đây (Ground tính một lần) phải cho đúng điểm như weather.simulate với cùng rng."""
    fid = sample(stf.frames("clear", sensor), 1)[0]
    pts, bx = stf.points(fid, sensor), stf.boxes(fid, sensor)
    ground = np.abs(Ground(pts, bx).h) < 0.15
    for v in (30, 100):
        a = tool_fog(pts, v, np.random.default_rng(7), ground)
        b, _ = weather.simulate(pts, bx, "fog", np.random.default_rng(7), v=v)
        print(sensor, fid, "V", v, "giống simulate:", a.shape == b.shape and np.allclose(a, b), len(pts), "->", len(a))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["measure", "check"])
    ap.add_argument("--sensor", choices=["hdl64", "vlp32"], required=True)
    ap.add_argument("--out")
    ap.add_argument("--procs", type=int, default=4)
    a = ap.parse_args()
    measure(a.sensor, a.out, a.procs) if a.cmd == "measure" else check(a.sensor)
