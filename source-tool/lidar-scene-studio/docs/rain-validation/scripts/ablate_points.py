"""Ablation mức điểm: tắt lần lượt từng thành phần mưa, đo khoảng cách giả–thật (cùng thước đo của rain_calib.py).

python ablate_points.py <dataroot đầy đủ> <lead_py> <out_dir> [--frames 200]
Cùng cách chọn frame và cùng seed với bước hiệu chỉnh, nên số của "lead cũ" và "đầy đủ (mới)" phải trùng bảng hiệu chỉnh.
"""
import argparse, csv, os, sys, time
from collections import defaultdict
from multiprocessing import Pool

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rain_calib as rc  # noqa: E402

NEW = dict(rc.DEFAULT, clutter_n=120, clutter_rmax=4.0)
OFF = 1e-6  # alpha_scale gần 0 = tắt suy giảm trong không khí (0 đúng thì chia cho 0)
CONFIGS = [
    ("day_du_moi", NEW),
    ("lead_cu", rc.DEFAULT),
    ("bo_suy_giam_alpha", dict(NEW, alpha_scale=OFF)),
    ("bo_duong_uot", dict(NEW, wet=0.0)),
    ("bo_giot_mua", dict(NEW, clutter_n=0)),
    ("chi_alpha", dict(NEW, wet=0.0, clutter_n=0)),
    ("chi_duong_uot", dict(NEW, alpha_scale=OFF, clutter_n=0)),
    ("chi_giot_mua", dict(NEW, alpha_scale=OFF, wet=0.0)),
]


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
    for sc in nusc.scene:  # y hệt rain_calib.main để chọn đúng các frame đó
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
    rows = []
    with Pool(os.cpu_count(), initializer=rc.init, initargs=(a.lead_py,)) as pool:
        real = {k: rc.aggregate([s for _, s in pool.map(rc.real_job, keys, chunksize=4)]) for k, keys in use.items()}
        for sp in ("train", "val"):
            if (sp, "dry") not in use or (sp, "rain") not in use:
                continue
            d = rc.distance(real[(sp, "dry")], real[(sp, "rain")])
            rows.append({"split": sp, "config": "khong_mua", **d})
            for name, p in CONFIGS:
                st = pool.map(rc.sim_job, [(k, p) for k in use[(sp, "dry")]], chunksize=4)
                rows.append({"split": sp, "config": name, **rc.distance(rc.aggregate(st), real[(sp, "rain")])})
                print(sp, name, rows[-1]["total"], f"{time.time() - t0:.0f} s", flush=True)
    with open(f"{a.out}/ablation_points.csv", "w", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader(); w.writerows(rows)
    print("->", f"{a.out}/ablation_points.csv")


if __name__ == "__main__":
    main()
