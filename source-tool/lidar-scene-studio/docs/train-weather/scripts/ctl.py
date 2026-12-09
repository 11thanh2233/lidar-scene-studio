"""ctl.py — gói cho nhánh đối chứng N và các tập thử theo cường độ (không sửa code repo, chỉ gọi lại trainexp/weather).

  python ctl.py noise --tv data.json --pack PACK --out PACK/train_noise_dir   (ghi PACK/train_noise)
  python ctl.py levels --tv data.json --pack PACK                          (ghi PACK_LV/test_rain_10 ...)

Nhánh N = "nhiễu thường cùng ngân sách": với MỖI frame, chạy đúng mô phỏng mưa/sương mà nhánh W nhận (cùng rng, cùng
mức), đếm số điểm bị mất và số điểm giả thêm gần cảm biến, rồi áp lên frame gốc CÙNG SỐ LƯỢNG đó nhưng không có vật lý:
bỏ điểm ngẫu nhiên đều (không theo khoảng cách hay độ phản xạ), thêm điểm giả rải đều 1,5–40 m (không dồn sát cảm biến),
rung 2 cm như mô hình "naive" của weather.py. Nếu W hơn N thì cái giúp là mô hình vật lý, không chỉ là "thêm nhiễu".
"""
import sys
import os
sys.path.insert(0, os.environ.get("LSS_DIR", "/kaggle/tmp/lss"))
import argparse, json
from pathlib import Path
import numpy as np
import trainexp as T
import weather
from core import load_ds, read_pts, recount

NEAR = 7.0   # m: điểm giả của mưa nằm 1,5–4 m, của sương quanh đỉnh 3–6,5 m
LEVELS = {"test_rain_10": ("rain", {"rate": 10}), "test_rain_50": ("rain", {"rate": 50}),
          "test_fog_30": ("fog", {"v": 30}), "test_fog_100": ("fog", {"v": 100}), "test_fog_150": ("fog", {"v": 150})}


def noise_like(p0, pw, key):
    """Ngân sách tính trong vùng detector thấy (vùng crop của trainexp), để bỏ điểm ở xa ngoài tầm không bị tính."""
    inside = lambda p: (np.abs(p[:, 0]) < T.R + 2) & (np.abs(p[:, 1]) < T.R + 2) & (p[:, 2] > -5) & (p[:, 2] < 3)
    near = lambda p: int((inside(p) & (np.linalg.norm(p[:, :3], axis=1) < NEAR)).sum())
    n_add = max(0, near(pw) - near(p0))
    idx_in = np.flatnonzero(inside(p0))
    n_keep = min(len(idx_in), max(0, int(inside(pw).sum()) - n_add))
    r2 = np.random.default_rng([99, key])
    keep = np.sort(r2.choice(idx_in, n_keep, replace=False))
    out = p0[keep].copy()
    out[:, :3] += r2.normal(0, 0.02, (len(out), 3)).astype(out.dtype)
    if n_add:
        src = p0[r2.choice(idx_in, n_add)].copy()
        r = np.linalg.norm(src[:, :3], axis=1)
        src[:, :3] *= (r2.uniform(1.5, T.R, n_add) / np.maximum(r, 1e-6))[:, None]
        src[:, 3] = p0[:, 3].min()
        out = np.vstack([out, src])
    return out, len(idx_in) - n_keep, n_add, len(idx_in)


def work_noise(job):
    fid, spec, seed, wx = job
    ds = T._W["ds"]
    fr = ds["frames"][fid]
    key = int(fid.encode().hex()[:12], 16)
    rng = np.random.default_rng([seed, key])          # y hệt trainexp.work → cùng mô hình, cùng mức với train_ins
    model = str(rng.choice(sorted(T.WX_TRAIN)))
    k, lo, hi = T.WX_TRAIN[model]
    par = {k: round(float(rng.uniform(lo, hi)), 1)}
    p0 = read_pts(ds, fr)
    pw, _ = weather.simulate(p0, fr["boxes"], model, rng, **par)
    out, n_drop, n_add, n_in = noise_like(p0, pw, key)
    boxes, dropped = recount(out, fr["boxes"])
    return fid, fr["group"], T.crop(out), T.rows(out, boxes), {
        "noise_" + model: 1, "labels_dropped": len(dropped), "pts_in": n_in, "pts_dropped": n_drop,
        "pts_added": n_add, "pts_weather": len(pw)}


def noise(a):
    T._W["limit"] = a.limit
    tv = load_ds(a.tv)
    split = json.load(open(a.pack / "split.json"))
    tr = T.subset(tv, set(split["train"]))
    T.work = work_noise          # pack() gọi T.work trong Pool (fork): dùng bản nhiễu thường
    info = T.pack(a.pack, "train_noise", tr, [], None, 1, a.procs, wx="train")
    w = info["why"]
    print(f"N: trung bình mỗi frame bỏ {w['pts_dropped'] / info['frames']:.0f} điểm "
          f"({w['pts_dropped'] / w['pts_in']:.1%}), thêm {w['pts_added'] / info['frames']:.0f} điểm giả", flush=True)


def levels(a):
    T._W["limit"] = a.limit
    tv = load_ds(a.tv)
    split = json.load(open(a.pack / "split.json"))
    te = T.subset(tv, set(split["test"]))
    for name, wx in LEVELS.items():
        T.pack(a.out, name, te, [], None, 2, a.procs, wx)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["noise", "levels"])
    ap.add_argument("--tv", type=Path, required=True)
    ap.add_argument("--pack", type=Path, required=True)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--procs", type=int, default=4)
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    {"noise": noise, "levels": levels}[a.cmd](a)
