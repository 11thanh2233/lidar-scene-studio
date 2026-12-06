"""trainexp.py — dữ liệu chèn vật có làm model phát hiện trẻ em và trâu bò tốt hơn không.

Bộ "nghèo": 40 scene Boston của gói trainval06. Trâu bò không có trong nuScenes; trẻ em chỉ có ở 2 scene (32 hộp).
Hai nhánh train cùng số bước, cùng seed, cùng frame nền:
  A  chỉ dữ liệu thật
  C  mỗi frame có 50% khả năng được thay bằng bản đã chèn (1 con bò từ mô hình 3D + 2 trẻ em lấy từ 2 scene có
     trẻ em), sinh bằng insert.insert_one, luật P1 (mặt đất, che khuất hai chiều, vùng lái được của bản đồ)
Tập thử (không frame nào của tập thử đi vào train, không vật nguồn nào của tập thử đi vào kho chèn của train):
  test_real   45 scene còn lại của gói 06, dữ liệu thật: lớp thường không được tụt, bò ảo không được báo
  test_syn    cùng các frame đó, chèn 1 con trâu (mô hình khác bò của train) + 2 trẻ em lấy từ scene-0103 (bản mini)
  child_real  scene-0103 bản mini (val chính thức của nuScenes): trẻ em thật

  python3 -I trainexp.py gen --tv data/nusc_tv06_extra.json --mini data/nusc_plus.json --out pack
  (sau đó: pillarnet.py train / eval trên máy có GPU)

Thí nghiệm thời tiết (lệnh weather): mưa/sương mô phỏng có giúp model nhận diện trong mưa THẬT không.
Gói 06 cùng một ngày, một thành phố (Boston); scene có chữ "rain" trong mô tả là mưa thật, còn lại là khô.
  A  chỉ scene khô thật
  W  mỗi frame có 50% khả năng được thay bằng chính frame đó phủ mưa hoặc sương mô phỏng (weather.py, mức ngẫu nhiên)
Tập thử: test_real (scene khô giữ lại, model W không được tụt), test_rain_real (MỌI scene mưa thật, không frame nào
vào train), test_rain_syn / test_fog_syn (test_real phủ mưa 25 mm/h / sương tầm nhìn 50 m). nuScenes không có sương
thật nên kết luận về sương chỉ dựa trên sương mô phỏng.
  python3 -I trainexp.py weather --tv data/nusc_tv06.json --out pack_wx
  python pillarnet.py train --pack pack_wx --arm W --seed 1 --out runs_wx/W_s1   (và --arm A)
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import argparse
import json
import math
import time
from collections import Counter
from multiprocessing import Pool

import numpy as np

import insert
import weather
from core import EGO, bev_overlap, ground, in_box, load_ds, read_pts, recount

CLASSES = ["car", "truck", "pedestrian", "child", "cattle", "cyclist"]
TO_CLS = {"car": "car", "truck": "truck", "bus": "truck", "trailer": "truck", "construction_vehicle": "truck",
          "pedestrian": "pedestrian", "pedestrian_child": "child", "cow": "cattle", "buffalo": "cattle",
          "bicycle": "cyclist", "motorcycle": "cyclist"}
R = 40.0                     # tầm của detector (m), cắt điểm ở R + 2
N_TRAIN = 40                 # số scene train, gồm 2 scene có trẻ em
CHILD_SCENES = ("scene-0592", "scene-0597")
TEST_CHILD = "scene-0103"
SIZE = {"cow": (2.3, 0.75, 1.45), "buffalo": (2.6, 0.95, 1.55), "pedestrian_child": (0.5, 0.5, 1.2)}
SPEC_TRAIN = [("cow", 5, 35), ("pedestrian_child", 8, 25), ("pedestrian_child", 8, 25)]
SPEC_TEST = [("buffalo", 5, 35), ("pedestrian_child", 8, 25), ("pedestrian_child", 8, 25)]
# ponytail: khoảng mức thời tiết khi train do mình chọn (mưa 2–50 mm/h như calib_rain.py quét; sương tầm nhìn 30–200 m)
WX_TRAIN = {"rain": ("rate", 2, 50), "fog": ("v", 30, 200)}
WX_TEST = {"test_rain_syn": ("rain", {"rate": 25}), "test_fog_syn": ("fog", {"v": 50})}
TEST_DRY = 0.25              # tỉ lệ scene khô giữ lại làm test_real

_W = {}  # dữ liệu dùng chung cho tiến trình con


def subset(ds, scenes):
    return {**ds, "frames": {k: f for k, f in ds["frames"].items() if f["group"] in scenes}}


def picks_for(ds, fid, spec, rng):
    """Điểm đặt ngẫu nhiên trên lòng đường (5–35 m), không chồng vật có sẵn: 'chạy qua đường'."""
    fr = ds["frames"][fid]
    g = ground(ds, fr, read_pts(ds, fr), fr["boxes"])
    taken, out = [dict(b) for b in fr["boxes"]], []
    for label, rmin, rmax in spec:
        l, w, h = SIZE[label]
        for _ in range(60):
            r, a, yaw = rng.uniform(rmin, rmax), rng.uniform(-math.pi, math.pi), float(rng.uniform(0, 2 * math.pi))
            x, y = r * math.cos(a), r * math.sin(a)
            # nhãn "road" để bắt điểm nằm trên lòng đường cả với trẻ em (người đi bộ được đứng trên vỉa hè)
            b = dict(x=x, y=y, z=0.0, length=l, width=w, height=h, yaw=yaw, label="road")
            if g.on_road(b) and not any(bev_overlap(b, o, 0.5) for o in taken + [EGO]):
                taken.append(b)
                out.append({"x": round(x, 2), "y": round(y, 2), "label": label,
                            **({"yaw": yaw} if label in insert.mesh.names() else {})})
                break
    return out


def rows(pts, boxes):
    """Hộp → [x, y, z tâm, dài, rộng, cao, yaw, lớp, số điểm, chèn?]; bỏ lớp không train (rào, cọc, ...)."""
    out = []
    for b in boxes:
        c = TO_CLS.get(b["label"])
        if c is None:
            continue
        out.append([round(float(b[k]), 3) for k in ("x", "y", "z", "length", "width", "height", "yaw")]
                   + [CLASSES.index(c), int(in_box(pts, b).sum()), int(bool(b.get("synthetic")))])
    return out


def crop(pts):
    p = pts[:, :3]
    m = (np.abs(p[:, 0]) < R + 2) & (np.abs(p[:, 1]) < R + 2) & (p[:, 2] > -5) & (p[:, 2] < 3)
    return np.round(p[m] * 100).astype(np.int16)  # cm, int16: đủ cho ±327 m


def work(job):
    """Một frame → (id, nhóm, điểm int16, hộp, lý do loại). wx: None, (model, tham số) cố định, hoặc "train" (ngẫu nhiên)."""
    fid, spec, seed, wx = job
    ds = _W["ds"]
    fr = ds["frames"][fid]
    rng = np.random.default_rng([seed, int(fid.encode().hex()[:12], 16)])
    if wx:
        if wx == "train":
            model = str(rng.choice(sorted(WX_TRAIN)))
            k, lo, hi = WX_TRAIN[model]
            wx = (model, {k: round(float(rng.uniform(lo, hi)), 1)})
        pts, _ = weather.simulate(read_pts(ds, fr), fr["boxes"], wx[0], rng, **wx[1])
        boxes, dropped = recount(pts, fr["boxes"])   # nhãn còn 0 điểm sau thời tiết: bỏ
        return fid, fr["group"], crop(pts), rows(pts, boxes), {wx[0]: 1, "labels_dropped": len(dropped)}
    if spec is None:
        pts = read_pts(ds, fr)
        return fid, fr["group"], crop(pts), rows(pts, fr["boxes"]), {}
    pk = picks_for(ds, fid, spec, rng)
    why = Counter()
    pts, boxes, _ = insert.insert_one(ds, fid, _W["bank"], Counter(), "p1", 0, seed, why=why, picks=pk)
    return fid, fr["group"], crop(pts), rows(pts, boxes), dict(why, asked=len(spec), picked=len(pk))


def init(ds, bank):
    _W["ds"], _W["bank"] = ds, bank


def pack(out: Path, name, ds, bank, spec, seed, procs, wx=None):
    """Ghi out/name/pts.bin (int16 x,y,z cm nối liền) + meta.json (vị trí trong pts.bin, hộp)."""
    d = out / name
    d.mkdir(parents=True, exist_ok=True)
    jobs = [(fid, spec, seed, wx) for fid in sorted(ds["frames"])][:_W.get("limit")]
    meta, off, why, t0 = [], 0, Counter(), time.time()
    with open(d / "pts.bin", "wb") as f, Pool(procs, init, (ds, bank)) as pool:
        for fid, grp, q, bx, w in pool.imap(work, jobs, chunksize=4):
            f.write(q.tobytes())
            meta.append({"id": fid, "scene": grp, "off": off, "n": len(q), "boxes": bx})
            off += len(q)
            why.update(w)
    syn = Counter(CLASSES[b[7]] for m in meta for b in m["boxes"] if b[9])
    info = {"frames": len(meta), "points": off, "inserted": dict(syn), "why": dict(why), "s": round(time.time() - t0)}
    json.dump({"classes": CLASSES, "r": R, "frames": meta, "info": info}, open(d / "meta.json", "w"))
    print(name, json.dumps(info, ensure_ascii=False), flush=True)
    return info


def gen(a):
    _W["limit"] = a.limit
    tv, mini = load_ds(a.tv), load_ds(a.mini)
    scenes = sorted({f["group"] for f in tv["frames"].values()})
    rng = np.random.default_rng(0)
    rest = [s for s in scenes if s not in CHILD_SCENES]
    train = sorted(CHILD_SCENES + tuple(rng.choice(rest, N_TRAIN - len(CHILD_SCENES), replace=False)))
    test = [s for s in scenes if s not in train]
    tr, te, ch = subset(tv, set(train)), subset(tv, set(test)), subset(mini, {TEST_CHILD})
    kid = lambda bank: [d for d in bank if d["box"]["label"] == "pedestrian_child"]
    bank_tr = kid(insert.build_bank(subset(tv, set(CHILD_SCENES))))     # trẻ em của 2 scene train
    bank_te = kid(insert.build_bank(ch))                                # trẻ em của scene-0103: chỉ dùng cho tập thử
    a.out.mkdir(parents=True, exist_ok=True)
    split = {"train": train, "test": test, "child_real": [TEST_CHILD],
             "bank_train_child": len(bank_tr), "bank_test_child": len(bank_te)}
    json.dump(split, open(a.out / "split.json", "w"), indent=1)
    print(json.dumps({k: (len(v) if isinstance(v, list) else v) for k, v in split.items()}), flush=True)
    for name, ds, bank, spec, seed in (("train_real", tr, [], None, 0), ("train_ins", tr, bank_tr, SPEC_TRAIN, 1),
                                       ("test_real", te, [], None, 0), ("test_syn", te, bank_te, SPEC_TEST, 2),
                                       ("child_real", ch, [], None, 0)):
        if a.only and name not in a.only:
            continue
        pack(a.out, name, ds, bank, spec, seed, a.procs)


def gen_wx(a):
    _W["limit"] = a.limit
    tv = load_ds(a.tv)
    desc = {f["group"]: f.get("desc", "").lower() for f in tv["frames"].values()}
    rain = sorted(s for s, d in desc.items() if a.match in d)
    dry = sorted(s for s in desc if s not in rain)
    test = sorted(np.random.default_rng(0).choice(dry, max(1, round(TEST_DRY * len(dry))), replace=False))
    train = [s for s in dry if s not in test]
    a.out.mkdir(parents=True, exist_ok=True)
    json.dump({"train": train, "test": test, "rain_real": rain, "match": a.match}, open(a.out / "split.json", "w"), indent=1)
    print(json.dumps({"train": len(train), "test_dry": len(test), "rain_real": len(rain)}), flush=True)
    tr, te = subset(tv, set(train)), subset(tv, set(test))
    sets = [("train_real", tr, 0, None), ("train_ins", tr, 1, "train"), ("test_real", te, 0, None),
            ("test_rain_real", subset(tv, set(rain)), 0, None)] + [(n, te, 2, w) for n, w in WX_TEST.items()]
    for name, ds, seed, wx in sets:
        if not a.only or name in a.only:
            pack(a.out, name, ds, [], None, seed, a.procs, wx)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gen")
    g.add_argument("--tv", type=Path, required=True)
    g.add_argument("--mini", type=Path, required=True)
    g.add_argument("--out", type=Path, required=True)
    g.add_argument("--procs", type=int, default=6)
    g.add_argument("--only", nargs="*")
    g.add_argument("--limit", type=int, help="chạy thử: chỉ N frame đầu mỗi tập")
    w = sub.add_parser("weather")
    w.add_argument("--tv", type=Path, required=True)
    w.add_argument("--out", type=Path, required=True)
    w.add_argument("--match", default="rain", help="chữ trong mô tả scene để xếp vào nhóm mưa thật (như calib_rain.py)")
    w.add_argument("--procs", type=int, default=6)
    w.add_argument("--only", nargs="*")
    w.add_argument("--limit", type=int, help="chạy thử: chỉ N frame đầu mỗi tập")
    a = ap.parse_args()
    (gen if a.cmd == "gen" else gen_wx)(a)
