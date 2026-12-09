"""E6 chẩn đoán: vì sao ô tô chèn ở 20–50 m bị detector tìm ra ít hơn vật nguồn (60% vs 85%).
KHÔNG sửa code của lead: mỗi biến thể chỉ vá tạm (monkeypatch) trong tiến trình này.
  python e6_run.py gen <variant> ; python e6_run.py det <variant> ; python e6_run.py ana
"""
import sys, json, math, csv
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import numpy as np
import core, insert, detcheck
from core import in_box, rng_m

W = Path("/kaggle/working")
DS = HERE / "data" / "nusc.json"
CKPT = Path("/tmp/pp_fpn_nus.pth")
SEEDS = list(range(42, 52))          # 10 seed; 42–46 = đúng bộ seed của lead
VARIANTS = {
    "base":   "y hệt code lead (tái lập 85% → 60%)",
    "margin": "kho vật lấy thêm điểm sát mép hộp (nới 0,25 m, bỏ điểm mặt đất)",
    "spin20": "chỉ xoay quanh cảm biến ±20° (giữ gần chỗ cũ)",
    "dz10":   "chênh mặt đất tối đa 0,1 m thay vì 0,5 m",
    "keep90": "chỉ nhận chỗ đặt mà vật chèn còn ≥ 90% số điểm sau che khuất",
}


def patch(v):
    if v == "spin20":
        def place_p1(d, scene, boxes, g, rng, why):
            obst = insert.obstacles(scene, g)
            for _ in range(insert.TRIES):
                dth = float(rng.uniform(-math.radians(20), math.radians(20)))
                res = insert.fit(d, *insert.rotate(d["pts"], d["box"], dth), scene, boxes, g, obst, why, {"dth": round(dth, 4)})
                if res:
                    return res
            return None
        insert.place_p1 = place_p1
    elif v == "margin":
        orig = insert.build_bank
        def build_bank(ds, min_pts=core.MIN_PTS, every=1, min_vis=insert.MIN_VIS, fids=None):
            bank, cache = orig(ds, min_pts, every, min_vis, fids), {}
            for d in bank:
                fid = d["id"].split("#")[0]
                if fid not in cache:
                    cache[fid] = core.read_pts(ds, ds["frames"][fid])
                pts, b = cache[fid], d["box"]
                m0 = in_box(pts, b)
                m1 = in_box(pts, b, 0.25) & ~m0 & (pts[:, 2] > d["gz"] + 0.2)
                d["pts"] = pts[m0 | m1]
            return bank
        insert.build_bank = build_bank
    elif v == "dz10":
        dfl = list(insert.fit.__defaults__)   # (free, max_dz, contra)
        dfl[1] = 0.1
        insert.fit.__defaults__ = tuple(dfl)
    elif v == "keep90":
        insert.KEEP_FRAC = 0.9


def out_dir(v):
    return Path("/tmp/e6") / v   # điểm sinh ra lớn, để ngoài /kaggle/working


def ratio_row(name, ps):
    n = len(ps)
    a = sum(p["ins"] is not None for p in ps)
    b = sum(p["don"] is not None for p in ps)
    ci = detcheck.diff_ci(ps)
    return {"nhom": name, "n_cap": n, "n_vat_nguon": len({p["donor"] for p in ps}),
            "recall_nguon": round(b / n, 3) if n else None, "recall_chen": round(a / n, 3) if n else None,
            "ti_le": round(a / b, 3) if b else None,
            "hieu": round(ci[0], 3) if ci else None, "ci_lo": round(ci[1], 3) if ci else None, "ci_hi": round(ci[2], 3) if ci else None}


def analyse(v, thr=detcheck.MAIN):
    out = out_dir(v)
    real = detcheck.rows(detcheck.load(out / "real"), *thr)[0]
    arms = {d.name: d for d in sorted(out.iterdir()) if d.name.startswith("p1_") and (d / "dets.json").exists()}
    rows = []
    for tag, keep in (("10 seed", SEEDS), ("5 seed lead", SEEDS[:5])):
        ps = detcheck.pairs(real, [detcheck.rows(detcheck.load(arms[f"p1_s{s}"]), *thr)[0] for s in keep if f"p1_s{s}" in arms])
        car = [p for p in ps if p["label"] == "car"]
        far = [p for p in car if 20 <= rng_m(p["b"]) < 50]
        groups = [("mọi lớp", ps), ("ô tô", car), ("ô tô 0–20 m", [p for p in car if rng_m(p["b"]) < 20]), ("ô tô 20–50 m", far),
                  ("ô tô 20–50 m, còn ≥90% điểm", [p for p in far if p["keep"] >= 0.9]),
                  ("ô tô 20–50 m, mất >10% điểm", [p for p in far if p["keep"] < 0.9]),
                  ("ô tô 20–50 m, vật nguồn cũng ở 20–50 m", [p for p in far if 20 <= rng_m(p["db"]) < 50]),
                  ("người đi bộ 20–50 m", [p for p in ps if p["label"] == "pedestrian" and 20 <= rng_m(p["b"]) < 50])]
        for name, g in groups:
            rows.append({"bien_the": v, "seed": tag, "nguong": f"{thr[0]}/{thr[1]}m", **ratio_row(name, g)})
    return rows


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "gen":
        v = sys.argv[2]
        patch(v)
        detcheck.gen(DS, out_dir(v), SEEDS, 3)
    elif cmd == "det":
        detcheck.det(out_dir(sys.argv[2]), None, CKPT, "cuda:0")
    elif cmd == "ana":
        allr = []
        for v in VARIANTS:
            if not out_dir(v).exists():
                continue
            for thr in (detcheck.MAIN, *detcheck.ALT):
                try:
                    allr += analyse(v, thr)
                except Exception as e:
                    print("ana lỗi", v, thr, repr(e))
        with open(W / "e6_ket_qua.csv", "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(allr[0]))
            w.writeheader(); w.writerows(allr)
        L = ["# E6 chẩn đoán: ô tô chèn 20–50 m", "", "Tỉ lệ = recall vật chèn / recall vật nguồn (KPI ≥ 0,9). Ngưỡng chính 0,3 / 1 m.", ""]
        for v, desc in VARIANTS.items():
            L += [f"## {v}: {desc}", "", "| Seed | Nhóm | Cặp | Nguồn | Chèn | Tỉ lệ | Hiệu (95%) |", "|---|---|---|---|---|---|---|"]
            for r in allr:
                if r["bien_the"] == v and r["nguong"] == "0.3/1.0m" and r["n_cap"]:
                    L.append(f"| {r['seed']} | {r['nhom']} | {r['n_cap']} | {r['recall_nguon']:.0%} | {r['recall_chen']:.0%} | {r['ti_le']} | "
                             f"{r['hieu']:+.2f} ({r['ci_lo']:+.2f} … {r['ci_hi']:+.2f}) |")
            L.append("")
        L += ["## Ô tô 20–50 m theo ngưỡng khác (10 seed)", "", "| Biến thể | Ngưỡng | Nguồn | Chèn | Tỉ lệ |", "|---|---|---|---|---|"]
        for r in allr:
            if r["nhom"] == "ô tô 20–50 m" and r["seed"] == "10 seed" and r["n_cap"]:
                L.append(f"| {r['bien_the']} | {r['nguong']} | {r['recall_nguon']:.0%} | {r['recall_chen']:.0%} | {r['ti_le']} |")
        (W / "E6_KET_QUA.md").write_text("\n".join(L) + "\n", encoding="utf-8")
        print("\n".join(L))
