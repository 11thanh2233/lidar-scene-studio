"""Hiệu chỉnh mưa giả theo mưa thật của nuScenes (blob 06), tất cả tham số cùng lúc, có tách tập hiệu chỉnh / kiểm tra.

Không sửa code lead: dùng nguyên weather.attenuate / Ground / rain_alpha, chỉ đặt tham số khi gọi
(RHO_MIN, WET_* là biến toàn cục của weather.py nên ghi đè lúc chạy là đủ). Thêm hai hiệu ứng lead chưa có:
  obj_dim   : intensity của điểm không phải mặt đất giảm (vật bị ướt)
  clutter   : số điểm giọt mưa và tầm xa nhất của chúng (lead: 3 × mm/h, 1,5–8 m)

Hiệu chỉnh: scene mưa thuộc TRAIN của blob 06 so với scene khô ban ngày cùng thành phố thuộc TRAIN.
Kiểm tra : cùng phép đo trên scene VAL (không dùng khi chọn tham số).
Khoảng cách giả–thật (càng nhỏ càng giống), cộng 6 thành phần:
  all     số điểm không phải mặt đất theo khoảng cách       mean |log tỉ lệ| theo bin
  ground  số điểm mặt đất theo khoảng cách                   mean |log tỉ lệ|
  box     trung vị số điểm trên mỗi hộp, theo lớp × khoảng cách  mean |log tỉ lệ|
  int_g   phân bố intensity mặt đất 5–30 m                   Wasserstein / IQR của thật
  int_o   phân bố intensity điểm trên vật                    Wasserstein / IQR của thật
  clutter số điểm lạ 2,5–6 m, cao hơn mặt đất, ngoài hộp     |log tỉ lệ|

python rain_calib.py <dataroot> <lead_py> <out_dir> [--configs 80] [--frames 150]
"""
import argparse, csv, json, os, sys, time, zlib
from collections import defaultdict
from multiprocessing import Pool

import numpy as np
from scipy.stats import wasserstein_distance

BINS = [2.5, 10, 20, 30, 40, 50, 70]
BOX_BINS = [0, 20, 35, 50]
CLS = ["car", "pedestrian", "truck", "barrier", "traffic_cone"]
W = None
FR = {}

DEFAULT = {"alpha_scale": 1.0, "rho_min": 0.05, "wet": 1.0, "obj_dim": 0.0, "clutter_n": 75, "clutter_rmax": 8.0}  # = lead, mưa 25 mm/h
SPACE = {"alpha_scale": [1, 2, 4, 8, 16, 26], "rho_min": [0.02, 0.05, 0.1, 0.2], "wet": [0.6, 0.8, 1.0, 1.2],
         "obj_dim": [0.0, 0.1, 0.2, 0.35, 0.5], "clutter_n": [0, 40, 120, 300, 600], "clutter_rmax": [4.0, 8.0]}


def init(lead_py):
    global W
    sys.path.insert(0, lead_py)
    import weather as W_
    W = W_


def load_frame(path, boxes):
    """Đọc keyframe, tính mặt đất một lần (không phụ thuộc tham số mưa)."""
    pts = np.fromfile(path, np.float32).reshape(-1, 5)
    ground = np.abs(W.Ground(pts, []).h) < 0.15
    return pts, ground, boxes


def simulate(pts, ground, p, rng, rate=25.0):
    """Mưa với tham số p. Trả (points, ground_mask của points ra)."""
    W.RHO_MIN = p["rho_min"]
    idx = np.arange(len(pts), dtype=np.float32)[:, None]
    x = np.hstack([pts, idx])
    alpha = W.rain_alpha(rate) * p["alpha_scale"]
    out = W.attenuate(x, alpha, rng, ground, p["wet"], scatter=0.0, clutter=0)
    g = ground[out[:, 5].astype(int)]
    out = out[:, :5].copy()
    out[~g, 3] *= 1 - p["obj_dim"]
    n = int(p["clutter_n"])
    if n:
        src = pts[rng.integers(0, len(pts), n)].copy()
        r = np.maximum(np.linalg.norm(src[:, :3], axis=1), 1e-6)
        src[:, :3] *= (rng.uniform(1.5, p["clutter_rmax"], n) / r)[:, None]
        src[:, 3] = pts[:, 3].min()
        out = np.vstack([out, src])
        g = np.concatenate([g, np.zeros(n, bool)])
    return out, g


def stats(pts, ground, boxes):
    """Thống kê một frame. boxes = [(class, dist, box nuScenes trong hệ cảm biến)]."""
    from nuscenes.utils.geometry_utils import points_in_box
    keep = np.linalg.norm(pts[:, :3], axis=1) >= 2.5
    pts, ground = pts[keep], ground[keep]
    R = np.hypot(pts[:, 0], pts[:, 1])
    inb = np.zeros(len(pts), bool)
    box_n, obj_int = [], []
    for c, d, b in boxes:
        m = points_in_box(b, pts[:, :3].T, wlh_factor=1.0)
        inb |= m
        box_n.append((c, d, int(m.sum())))
        if m.any():
            obj_int.append(pts[m, 3])
    z = pts[:, 2]
    zg = np.median(z[ground]) if ground.any() else -1.8
    clutter = int(((R > 2.5) & (R < 6) & ~ground & ~inb & (z > zg + 0.3) & (z < zg + 3)).sum())
    gi = pts[ground & (R > 5) & (R < 30), 3]
    rs = np.random.default_rng(0)
    sub = lambda a: a[rs.integers(0, len(a), 150)] if len(a) else a
    oi = np.concatenate(obj_int) if obj_int else np.zeros(0)
    return {"all": np.histogram(R[~ground], BINS)[0], "ground": np.histogram(R[ground], BINS)[0],
            "box": box_n, "int_g": sub(gi), "int_o": sub(oi), "clutter": clutter}


def aggregate(st):
    agg = {"all": np.mean([s["all"] for s in st], 0), "ground": np.mean([s["ground"] for s in st], 0),
           "clutter": float(np.mean([s["clutter"] for s in st])),
           "int_g": np.concatenate([s["int_g"] for s in st]), "int_o": np.concatenate([s["int_o"] for s in st])}
    bx = defaultdict(list)
    for s in st:
        for c, d, n in s["box"]:
            k = np.searchsorted(BOX_BINS, d, side="right") - 1
            if c in CLS and 0 <= k < len(BOX_BINS) - 1:
                bx[(c, k)].append(n)
    agg["box"] = {k: (float(np.median(v)), len(v)) for k, v in bx.items()}
    return agg


def distance(a, real):
    L = lambda x, y: np.abs(np.log((np.asarray(x) + 1) / (np.asarray(y) + 1)))
    keys = [k for k in real["box"] if k in a["box"] and real["box"][k][1] >= 20 and a["box"][k][1] >= 20]
    iqr = lambda v: max(np.subtract(*np.percentile(v, [75, 25])), 1.0)
    wd = lambda x, y: wasserstein_distance(x, y) / iqr(y) if len(x) and len(y) else np.nan
    d = {"all": float(L(a["all"], real["all"]).mean()), "ground": float(L(a["ground"], real["ground"]).mean()),
         "box": float(np.mean([L(a["box"][k][0], real["box"][k][0]) for k in keys])) if keys else np.nan,
         "int_g": wd(a["int_g"], real["int_g"]), "int_o": wd(a["int_o"], real["int_o"]),
         "clutter": float(L(a["clutter"], real["clutter"]))}
    d["total"] = float(np.nansum([d["all"], d["ground"], d["box"], 0.5 * d["int_g"], 0.5 * d["int_o"], 0.5 * d["clutter"]]))
    return {k: round(float(v), 4) for k, v in d.items()}


def real_job(key):
    path, boxes = FR[key]
    pts, ground, boxes = load_frame(path, boxes)
    return key, stats(pts, ground, boxes)


def sim_job(args):
    key, p = args
    path, boxes = FR[key]
    pts, ground, boxes = load_frame(path, boxes)
    rng = np.random.default_rng([7, zlib.crc32(path.encode())])
    out, g = simulate(pts, ground, p, rng)
    return stats(out, g, boxes)


def main():
    global FR
    ap = argparse.ArgumentParser()
    ap.add_argument("root"); ap.add_argument("lead_py"); ap.add_argument("out")
    ap.add_argument("--configs", type=int, default=80)
    ap.add_argument("--frames", type=int, default=150, help="số frame khô mỗi tập để mô phỏng")
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    init(a.lead_py)
    from nuscenes import NuScenes
    from nuscenes.eval.detection.utils import category_to_detection_name
    from nuscenes.utils import splits
    nusc = NuScenes("v1.0-trainval", a.root, verbose=False)
    train, val = set(splits.train), set(splits.val)
    groups = defaultdict(list)  # (split, kind) -> [frame key]
    loc_count = defaultdict(int)
    info = []
    for sc in nusc.scene:
        s = nusc.get("sample", sc["first_sample_token"])
        if not os.path.exists(os.path.join(a.root, nusc.get("sample_data", s["data"]["LIDAR_TOP"])["filename"])):
            continue
        desc = sc["description"].lower()
        kind = "rain" if "rain" in desc else ("night" if "night" in desc else "dry")
        loc = nusc.get("log", sc["log_token"])["location"]
        split = "train" if sc["name"] in train else ("val" if sc["name"] in val else None)
        info.append((sc, kind, loc, split))
        if kind == "rain":
            loc_count[loc] += 1
    LOC = max(loc_count, key=loc_count.get)
    for sc, kind, loc, split in info:
        if loc != LOC or split is None or kind == "night":
            continue
        tok = sc["first_sample_token"]
        while tok:
            s = nusc.get("sample", tok)
            sd = s["data"]["LIDAR_TOP"]
            path, boxes, _ = nusc.get_sample_data(sd)
            bx = [(category_to_detection_name(b.name), round(float(np.hypot(*b.center[:2])), 1), b) for b in boxes
                  if category_to_detection_name(b.name)]
            FR[sd] = (path, bx)
            groups[(split, kind)].append(sd)
            tok = s["next"]
    print(LOC, {f"{k[0]}_{k[1]}": len(v) for k, v in groups.items()}, flush=True)
    rs = np.random.default_rng(a.seed)
    pick = lambda v, n: sorted(rs.choice(v, min(n, len(v)), replace=False).tolist())
    use = {k: pick(v, a.frames if k[1] == "dry" else 3 * a.frames) for k, v in groups.items()}
    t0 = time.time()
    with Pool(os.cpu_count(), initializer=init, initargs=(a.lead_py,)) as pool:
        real = {}
        for k, keys in use.items():
            real[k] = aggregate([s for _, s in pool.map(real_job, keys, chunksize=4)])
        print(f"thống kê thật xong, {time.time() - t0:.0f} s", flush=True)
        cfgs = [("lead_default", DEFAULT)]
        for i in range(a.configs):
            cfgs.append((f"c{i:03d}", {k: (float(rs.choice(v))) for k, v in SPACE.items()}))
        rows = []
        base = {"name": "no_rain(real_dry)", **{f"train_{k}": v for k, v in distance(real[("train", "dry")], real[("train", "rain")]).items()}}
        rows.append(base)
        for j, (name, p) in enumerate(cfgs):
            st = pool.map(sim_job, [(k, p) for k in use[("train", "dry")]], chunksize=4)
            d = distance(aggregate(st), real[("train", "rain")])
            rows.append({"name": name, **p, **{f"train_{k}": v for k, v in d.items()}})
            if j % 10 == 0:
                print(f"{j}/{len(cfgs)} cấu hình, {time.time() - t0:.0f} s, tốt nhất tới giờ:",
                      min(r["train_total"] for r in rows[1:]), flush=True)
        best = min(rows[1:], key=lambda r: r["train_total"])
        bp = {k: best[k] for k in DEFAULT}
        # kiểm tra trên VAL: lead mặc định, tốt nhất, và không mưa
        if ("val", "dry") in use and ("val", "rain") in use:
            for r in (rows[0], rows[1], best):
                p = DEFAULT if r["name"] == "lead_default" else bp
                if r["name"].startswith("no_rain"):
                    d = distance(real[("val", "dry")], real[("val", "rain")])
                else:
                    d = distance(aggregate(pool.map(sim_job, [(k, p) for k in use[("val", "dry")]], chunksize=4)), real[("val", "rain")])
                r.update({f"val_{k}": v for k, v in d.items()})
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with open(f"{a.out}/calib_search.csv", "w", newline="") as f:
        w = csv.DictWriter(f, keys)
        w.writeheader(); w.writerows(rows)
    json.dump({"best": bp, "best_name": best["name"], "location": LOC,
               "frames": {f"{k[0]}_{k[1]}": len(v) for k, v in use.items()}}, open(f"{a.out}/best_params.json", "w"), indent=1)
    # bảng chi tiết để vẽ: thật khô / thật mưa / lead / tốt nhất trên VAL
    print("tốt nhất:", best["name"], bp, f"{time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
