"""validate.py — checker "scene hợp lệ" độc lập với bộ sinh, và bộ sinh bẫy QC để kiểm định chính checker.

Mã E chặn (scene không hợp lệ), mã W chỉ cảnh báo cho người duyệt:
  E1_overlap   hộp chèn giao hộp khác (hoặc xe ego) trên BEV           ┐
  E2_off_road  đáy hộp không nằm trọn trên vùng lái được               ├ tiêu chí CHÍNH THỨC của đề
  E3_float / E3_sink  đáy cao hơn mặt đất > 0,45 m / thấp hơn > 0,25 m ┘
  E4_occupied  chỗ đặt vốn có vật cản trong scene gốc (xuyên tường, đè xe chưa gán nhãn)
  E5_empty     sau z-buffer vật không còn điểm nào nhìn thấy (nhãn ma)
  W5_sparse    còn < 5 điểm nhìn thấy
  W6_density   số điểm lệch khỏi dải P5–P95 của vật thật cùng lớp, cùng khoảng cách
  W7_no_shadow số điểm scene nằm sau vật > 50% số điểm của vật (thiếu bóng che)
  W8_wrong_way phương tiện nằm trong làn nhưng lệch hướng làn > 126° (chỉ khi có bản đồ)
  W9_unreal    điểm "giống vật chèn" của realism.py > 0,9 (chỉ khi truyền --realism weights.json)

  python validate.py check --ds out/p1/dataset.json               # chấm scene tổng hợp
  python validate.py real  --ds data/vf.json                      # tỉ lệ cờ trên nhãn thật (báo nhầm nền)
  python validate.py traps --ds out/p1/dataset.json --out out/traps   # sinh scene bẫy + đáp án
  python validate.py check --ds out/traps/dataset.json --answer out/traps/MANIFEST.csv   # recall của checker
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # để chạy được với python3 -I

import argparse
import csv
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from core import (EGO, META_KEYS, MIN_PTS, OBST_H, Ground, bev_overlap, ground, in_box, load_ds, occlude, rate, read_pts,
                  rng_m, save_ds, wrong_way)

FLOAT_M, SINK_M = 0.45, 0.25  # ngưỡng selfcheck Day 13 (bất đối xứng vì ước lượng mặt đất hơi thấp)
OFFICIAL = ("E1_overlap", "E2_off_road", "E3_float", "E3_sink")


def density_ref(ds) -> dict:
    """Dải P5–P95 số điểm của vật THẬT theo (lớp, bin 10 m). Bin < 8 mẫu thì không dùng."""
    acc = defaultdict(list)
    for fr in ds["frames"].values():
        for b in fr["boxes"]:
            if not b.get("synthetic") and "n_pts" in b:
                acc[(b["label"], int(rng_m(b) // 10))].append(b["n_pts"])
    return {k: (np.percentile(v, 5), np.percentile(v, 95)) for k, v in acc.items() if len(v) >= 8}


FREE_SKIP = ("E1_overlap", "E2_off_road", "E4_occupied", "W8_wrong_way")  # vật đặt tự do (cảnh tai nạn) được miễn


def check_box(b, others, g, obst, scene, ref, skip=()):
    codes = []
    if b.get("free"):  # người dùng cố ý bỏ luật đặt vật; ghi I_free để kết quả vẫn cho thấy có bao nhiêu vật được miễn
        skip = (*skip, *FREE_SKIP)
    if any(bev_overlap(b, o) for o in others + [EGO]):
        codes.append("E1_overlap")
    if not g.on_road(b):
        codes.append("E2_off_road")
    gap = (b["z"] - b["height"] / 2) - g.z(b["x"], b["y"])
    if gap > FLOAT_M:
        codes.append("E3_float")
    if gap < -SINK_M:
        codes.append("E3_sink")
    if obst is not None and in_box(obst, b, 0.2).sum() > 3:
        codes.append("E4_occupied")
    inside = in_box(scene, b)
    n_vis = n_shadow = 0
    if inside.any():
        keep_s, keep_o = occlude(scene[~inside], scene[inside])
        n_vis, n_shadow = int(keep_o.sum()), int((~keep_s).sum())
    if n_vis == 0:
        codes.append("E5_empty")
    elif n_vis < MIN_PTS:
        codes.append("W5_sparse")
    lo_hi = ref.get((b["label"], int(rng_m(b) // 10)))
    if lo_hi and n_vis and not lo_hi[0] / 2 <= n_vis <= lo_hi[1] * 2:
        codes.append("W6_density")
    if wrong_way(g, b):
        codes.append("W8_wrong_way")
    if n_shadow > 0.5 * max(inside.sum(), 1):  # vật thật: P95 của tỉ lệ này là 0,30; vật dán kiểu B0: trung vị 0,69
        codes.append("W7_no_shadow")
    codes = [c for c in codes if c not in skip] + (["I_free"] if b.get("free") else [])
    return codes, {"dist_m": round(rng_m(b), 1), "n_pts": int(inside.sum()), "n_visible": n_vis,
                   "ground_gap_m": round(float(gap), 2)}


def check(ds, real=False, tick=None):
    """Trả (rows, scenes). real=True: coi mọi nhãn thật như vật chèn để đo tỉ lệ cờ nền."""
    ref = {} if real else density_ref(ds)
    rows, scenes = [], {}
    for fid, fr in sorted(ds["frames"].items()):
        scene = read_pts(ds, fr)
        if tick:
            tick()
        if real:
            g, obst = ground(ds, fr, scene, fr["boxes"], drop_box_points=True), None
            targets = list(enumerate(fr["boxes"]))
        else:
            parent = read_pts(ds, fr, "parent_bin")
            g = ground(ds, fr, parent, [b for b in fr["boxes"] if not b.get("synthetic")], parent=True)
            obst = parent[g.h > OBST_H[0]]
            targets = [(i, b) for i, b in enumerate(fr["boxes"]) if b.get("synthetic")]
        bad_off = bad_ext = 0
        for i, b in targets:
            others = [o for j, o in enumerate(fr["boxes"]) if j != i]
            # nhãn thật, không có bản đồ: bỏ E2 vì chính vật đang che mất mặt đường dưới nó (xem road_probe)
            no_map = real and not (ds.get("map_root") and fr.get("pose"))
            codes, info = check_box(b, others, g, obst, scene, ref, skip=("E2_off_road",) if no_map else ())
            rows.append({"scene": fid, "idx": i, "label": b["label"], **info, "codes": " ".join(codes)})
            bad_off += any(c in OFFICIAL for c in codes)
            bad_ext += any(c.startswith("E") for c in codes)
        # scene không chèn được vật nào thì không tính là scene hợp lệ (tránh "hợp lệ vì rỗng")
        scenes[fid] = {"inserted": len(targets), "valid_official": bool(targets) and not bad_off,
                       "valid_extended": bool(targets) and not bad_ext}
    return rows, scenes


def road_probe(ds) -> tuple[int, int]:
    """Độ nhạy của phép kiểm on_road trên chỗ CHẮC CHẮN là đường: làn xe ego đang chạy.

    Đặt hộp cỡ ô tô tại (0, ±d) dọc trục xe; bỏ chỗ đang có vật thật hoặc vật cản. Trả (số đạt, số thử).
    """
    ok = n = 0
    for fr in ds["frames"].values():
        pts = read_pts(ds, fr)
        g = ground(ds, fr, pts, fr["boxes"])
        obst = pts[g.h > OBST_H[0]]
        for d in (8, 12, 16, 20, 25, 30):
            for s in (-1, 1):
                b = dict(EGO, y=s * d, length=4.5, width=1.8, z=g.z(0, s * d) + 0.8, height=1.6, label="car")
                if any(bev_overlap(b, o, 0.5) for o in fr["boxes"]) or in_box(obst, b, 0.2).sum() > 3:
                    continue
                n += 1
                ok += g.on_road(b)
    return ok, n


def summarize(rows, scenes, allow_empty: bool = False) -> dict:
    """allow_empty (lô từ bản mô tả cảnh): frame không có vật chèn (lô chỉ thời tiết, vật chưa vào tầm) đếm riêng ở
    "empty", không nằm trong mẫu số của tỉ lệ hợp lệ. Mặc định thì frame rỗng vẫn tính là không hợp lệ như trước."""
    empty = sum(not s["inserted"] for s in scenes.values()) if allow_empty else 0
    n = len(scenes) - empty
    k_off = sum(s["valid_official"] for s in scenes.values())
    k_ext = sum(s["valid_extended"] for s in scenes.values())
    codes = Counter(c for r in rows for c in r["codes"].split())
    txt = lambda k: rate(k, n) if n or not allow_empty else "không có vật chèn (lô chỉ thời tiết)"
    return {"scenes": n, "objects": len(rows), "valid_official": k_off, "valid_extended": k_ext,
            "valid_official_txt": txt(k_off), "valid_extended_txt": txt(k_ext),
            "codes": dict(sorted(codes.items())), **({"empty": empty} if allow_empty else {})}


# ---------------------------------------------------------------- bẫy QC
EXPECT = {"float": {"E3_float"}, "sink": {"E3_sink"}, "overlap": {"E1_overlap"},
          "off_road": {"E2_off_road", "E4_occupied"}, "empty": {"E5_empty"}}


def make_traps(ds, out: Path, seed: int, frac: float = 0.6):
    """Chèn lỗi đã biết vào scene tổng hợp. Dùng cho hai việc:
    (1) đo recall của checker ("script bắt đủ lỗi đã chèn thì mới đáng tin" — Day 09);
    (2) làm scene bẫy trộn vào lô duyệt để đo độ tỉnh táo của người duyệt (Day 08).
    """
    rng = np.random.default_rng(seed)
    (out / "points").mkdir(parents=True, exist_ok=True)
    frames, answer = {}, []
    kinds = list(EXPECT)
    for fid, fr in sorted(ds["frames"].items()):
        scene = read_pts(ds, fr)
        boxes = [dict(b) for b in fr["boxes"]]
        syn = [i for i, b in enumerate(boxes) if b.get("synthetic")]
        kind = "clean"
        if syn and rng.random() < frac:
            kind = kinds[len(answer) % len(kinds)]  # xoay vòng để mỗi loại lỗi có số bẫy gần bằng nhau
            i = int(rng.choice(syn))
            b = boxes[i]
            m = in_box(scene, b)
            dx = dy = dz = 0.0
            if kind == "float":
                dz = 0.7
            elif kind == "sink":
                dz = -0.5
            elif kind == "overlap":
                o = min((o for o in boxes if not o.get("synthetic")), key=lambda o: math.dist((o["x"], o["y"]), (b["x"], b["y"])))
                dx, dy = o["x"] + 0.1 - b["x"], o["y"] + 0.1 - b["y"]  # gần trùng tâm: vật nhỏ (cọc tiêu) cũng chắc chắn chồng
            elif kind == "off_road":  # dời vào giữa một cụm vật cản (tường, cây, xe chưa gán nhãn)
                parent = read_pts(ds, fr, "parent_bin")
                g = Ground(parent, [x for x in boxes if not x.get("synthetic")])
                cand = parent[(g.h > 1.0) & (g.h < 2.0) & (np.hypot(parent[:, 0], parent[:, 1]) > 6)]
                t = cand[rng.integers(len(cand))]
                dx, dy = float(t[0]) - b["x"], float(t[1]) - b["y"]
            if kind == "empty":
                scene = scene[~m]
            else:
                scene[m, :3] += (dx, dy, dz)
                boxes[i] = dict(b, x=b["x"] + dx, y=b["y"] + dy, z=b["z"] + dz)
            answer.append({"scene": fid, "idx": i, "injected": kind})
        rel = f"points/{fid}.bin"
        scene.astype(np.float32).tofile(out / rel)
        frames[fid] = dict(fr, bin=rel, boxes=boxes, trap=kind != "clean")
    save_ds({"name": ds.get("name", "ds") + "-traps", "frames": frames, **{k: ds[k] for k in META_KEYS if k in ds}},
            out / "dataset.json")
    with (out / "MANIFEST.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, ["scene", "idx", "injected"])
        w.writeheader()
        w.writerows(answer)
    return Counter(a["injected"] for a in answer)


def score_traps(rows, answer_csv: Path) -> dict:
    """Recall theo loại lỗi chèn + tỉ lệ báo nhầm E trên vật không bị chèn lỗi."""
    ans = {(a["scene"], int(a["idx"])): a["injected"] for a in csv.DictReader(answer_csv.open())}
    hit, tot, fp, clean = Counter(), Counter(), 0, 0
    for r in rows:
        kind = ans.get((r["scene"], r["idx"]))
        codes = set(r["codes"].split())
        if kind:
            tot[kind] += 1
            hit[kind] += bool(codes & EXPECT[kind])
        else:
            clean += 1
            fp += any(c.startswith("E") for c in codes)
    return {"recall": {k: rate(hit[k], tot[k]) for k in tot}, "recall_all": rate(sum(hit.values()), sum(tot.values())),
            "false_alarm_on_clean_objects": rate(fp, clean)}


def write_rows(rows, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]) if rows else ["scene"])
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["check", "real", "traps"])
    ap.add_argument("--ds", type=Path, required=True)
    ap.add_argument("--out", type=Path, help="traps: thư mục ra; check/real: thư mục ghi checks.csv + summary.json")
    ap.add_argument("--answer", type=Path, help="MANIFEST.csv của bộ bẫy để chấm recall")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--realism", type=Path, help="check: weights.json của realism.py, thêm cảnh báo W9_unreal")
    a = ap.parse_args()
    ds = load_ds(a.ds)
    if a.cmd == "traps":
        print(json.dumps(dict(make_traps(ds, a.out, a.seed)), ensure_ascii=False))
    else:
        rows, scenes = check(ds, real=a.cmd == "real")
        if a.realism and a.cmd == "check":   # chỉ là cảnh báo: không đổi số scene hợp lệ
            import realism
            realism.flag(ds, rows, json.loads(a.realism.read_text(encoding="utf-8"))["appearance"])
        out = summarize(rows, scenes)
        if a.cmd == "real":  # với nhãn thật chỉ tỉ lệ theo vật mới có nghĩa
            n = len(rows)
            out = {"objects": n, "flag_rate": {c: rate(k, n) for c, k in out["codes"].items()},
                   "on_road_pass_on_ego_lane_probes": rate(*road_probe(ds))}
        if a.answer:
            out["calibration"] = score_traps(rows, a.answer)
        d = a.out or a.ds.parent
        write_rows(rows, d / "checks.csv")
        (d / "summary.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
        print(json.dumps(out, ensure_ascii=False, indent=1))
