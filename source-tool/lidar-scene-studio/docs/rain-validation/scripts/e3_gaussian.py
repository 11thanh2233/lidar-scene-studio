"""E3 bổ sung: mưa giả có giống mưa thật hơn NHIỄU NGẪU NHIÊN không (không chỉ hơn "không mưa").

Cùng thước đo, cùng frame, cùng seed với ablate_points.py / rain_calib.py (khoảng cách giả–thật cộng 6 thành phần,
có 2 thành phần Wasserstein cho intensity). Các cấu hình so với mưa thật:
  khong_mua           frame khô để nguyên (mốc của báo cáo cũ)
  mua_gia             mô hình mưa đã chốt (= "day_du_moi" của ablate_points.py)
  gauss_p{p}          nhiễu Gauss theo đúng câu chữ đề bài (weather.simulate model="naive"): bỏ ngẫu nhiên đều p
                      số điểm + nhiễu vị trí N(0; 2 cm). p chọn trên TRAIN (lưới 0,02–0,5), báo VAL; như mưa giả
                      cũng được hiệu chỉnh trên TRAIN.
  ngau_nhien_cung_ngan_sach
                      mỗi frame bỏ ĐÚNG số điểm mà mưa giả bỏ (chọn đều ngẫu nhiên) và thêm ĐÚNG số điểm mưa giả
                      thêm, đặt đều 1,5–40 m trên hướng của tia có thật, intensity lấy ngẫu nhiên trong frame, rung 2 cm.
                      Giống nhánh đối chứng N của phần train (docs/train-weather).

python e3_gaussian.py <dataroot đầy đủ> <thư mục weather.py> <out_dir> [--frames 200]
"""
import argparse, csv, os, sys, time, zlib
from collections import defaultdict
from multiprocessing import Pool

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rain_calib as rc  # noqa: E402
from ablate_points import NEW  # noqa: E402  mô hình mưa đã chốt

P_GRID = [0.02, 0.05, 0.1, 0.2, 0.3, 0.5]


def _load(key):
    path, boxes = rc.FR[key]
    pts, ground, boxes = rc.load_frame(path, boxes)
    rng = np.random.default_rng([7, zlib.crc32(path.encode())])   # cùng seed với rc.sim_job
    return pts, ground, boxes, rng


def gauss_job(args):
    key, p = args
    pts, ground, boxes, rng = _load(key)
    x = np.hstack([pts, np.arange(len(pts), dtype=np.float32)[:, None]])
    out, _ = rc.W.simulate(x, [], "naive", rng, p=p)
    g = ground[out[:, 5].astype(int)]
    return rc.stats(out[:, :5].astype(np.float32), g, boxes)


def matched_job(key):
    pts, ground, boxes, rng = _load(key)
    rain, _ = rc.simulate(pts, ground, NEW, np.random.default_rng([7, zlib.crc32(rc.FR[key][0].encode())]))
    n_add = int(NEW["clutter_n"])
    n_drop = len(pts) - (len(rain) - n_add)
    keep = np.sort(rng.choice(len(pts), len(pts) - n_drop, replace=False))
    out, g = pts[keep].copy(), ground[keep]
    out[:, :3] += rng.normal(0, 0.02, (len(out), 3))
    src = pts[rng.integers(0, len(pts), n_add)].copy()
    r = np.maximum(np.linalg.norm(src[:, :3], axis=1), 1e-6)
    src[:, :3] *= (rng.uniform(1.5, 40.0, n_add) / r)[:, None]
    src[:, 3] = pts[rng.integers(0, len(pts), n_add), 3]
    return rc.stats(np.vstack([out, src]).astype(np.float32), np.concatenate([g, np.zeros(n_add, bool)]), boxes), n_drop, n_add


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root"); ap.add_argument("lead_py"); ap.add_argument("out")
    ap.add_argument("--frames", type=int, default=200)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    rc.init(a.lead_py)
    from nuscenes import NuScenes
    from nuscenes.eval.detection.utils import category_to_detection_name
    from nuscenes.utils import splits
    nusc = NuScenes("v1.0-trainval", a.root, verbose=False)
    train, val = set(splits.train), set(splits.val)
    groups, loc_count, info = defaultdict(list), defaultdict(int), []
    for sc in nusc.scene:  # y hệt rain_calib.main / ablate_points.main để chọn đúng các frame đó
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
            rc.FR[sd] = (path, bx)
            groups[(split, kind)].append(sd)
            tok = s["next"]
    rs = np.random.default_rng(a.seed)
    pick = lambda v, n: sorted(rs.choice(v, min(n, len(v)), replace=False).tolist())
    use = {k: pick(v, a.frames if k[1] == "dry" else 3 * a.frames) for k, v in groups.items()}
    print(LOC, {f"{k[0]}_{k[1]}": len(v) for k, v in use.items()}, flush=True)
    t0 = time.time()
    rows, budget = [], {}
    with Pool(os.cpu_count(), initializer=rc.init, initargs=(a.lead_py,)) as pool:
        real = {k: rc.aggregate([s for _, s in pool.map(rc.real_job, keys, chunksize=4)]) for k, keys in use.items()}
        for sp in ("train", "val"):
            if (sp, "dry") not in use or (sp, "rain") not in use:
                continue
            ref, dry = real[(sp, "rain")], use[(sp, "dry")]
            add = lambda name, agg, **kw: rows.append({"split": sp, "config": name, **kw, **rc.distance(agg, ref)})
            add("khong_mua", real[(sp, "dry")])
            add("mua_gia", rc.aggregate(pool.map(rc.sim_job, [(k, NEW) for k in dry], chunksize=4)))
            for p in P_GRID:
                add(f"gauss_p{p}", rc.aggregate(pool.map(gauss_job, [(k, p) for k in dry], chunksize=4)), p=p)
                print(sp, rows[-1]["config"], rows[-1]["total"], f"{time.time() - t0:.0f} s", flush=True)
            res = pool.map(matched_job, dry, chunksize=4)
            budget[sp] = (float(np.mean([r[1] for r in res])), float(np.mean([r[2] for r in res])))
            add("ngau_nhien_cung_ngan_sach", rc.aggregate([r[0] for r in res]))
            for r in rows[-len(P_GRID) - 3:]:
                print(sp, r["config"], r["total"], flush=True)
    best_p = min((r for r in rows if r["split"] == "train" and r["config"].startswith("gauss_")), key=lambda r: r["total"])["p"]
    for r in rows:
        r["chon_tren_train"] = int(r["config"] == f"gauss_p{best_p}")
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with open(f"{a.out}/e3_gaussian.csv", "w", newline="") as f:
        w = csv.DictWriter(f, keys)
        w.writeheader(); w.writerows(rows)
    print("p tốt nhất trên train:", best_p, "| ngân sách (bỏ, thêm) mỗi frame:", budget)
    print("->", f"{a.out}/e3_gaussian.csv", f"{time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
