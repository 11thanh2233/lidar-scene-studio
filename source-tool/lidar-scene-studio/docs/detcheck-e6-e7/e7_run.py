"""E7: ô tô chèn ở 20–50 m bị detector chấm kém hơn vì BỐI CẢNH nơi đặt hay vì KHÂU XỬ LÝ ĐIỂM của insert.py.
KHÔNG sửa code của lead (btc/main 7177662, cùng bản với E6): mọi nhánh chỉ gọi lại hàm của insert.py hoặc vá tạm trong tiến trình này.

Nhánh (cùng 2 scene val mini, cùng kho vật như detcheck.gen, 10 seed 42–51):
  p1_s*      P1 y hệt code lead (= E6 base)
  b0_s*      B0 của lead: dán đúng toạ độ cũ sang scene khác, không xoay, không bám đất, không che khuất
  z0_s*      P1 nhưng góc xoay = 0: cùng toạ độ cũ sang scene khác, vẫn qua mọi bước của fit (bám đất, luật, che khuất)
  self_raw   chính frame gốc: xoá điểm trong hộp vật nguồn rồi dán lại y nguyên (phải trùng vật thật, để kiểm tra phép đo)
  self_occ   như self_raw nhưng qua che khuất hai chiều core.occlude (không đổi độ cao)
  self_fit   như self_raw nhưng qua insert.fit(free=True): hạ theo mặt đất scene đích + che khuất, đúng khâu xử lý điểm của P1
Phép (1) tách lý do trượt (score < 0,3 hay lệch tâm > 1 m) cho vật chèn và cho chính vật nguồn của nó.

  python e7_run.py gen ; python e7_run.py det ; python e7_run.py ana
"""
import sys, json, math, csv
from collections import Counter
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import numpy as np
import core, insert, detcheck
from core import in_box, rng_m, load_ds, save_ds, read_pts, recount, occlude

W = Path("/kaggle/working")
DS = HERE / "data" / "nusc.json"
CKPT = Path("/tmp/pp_fpn_nus.pth")
OUT = Path("/tmp/e7")
SEEDS = list(range(42, 52))
K = 3
FAMILIES = {   # tên, mô tả
    "p1": "P1 code lead (xoay quanh cảm biến sang scene khác)",
    "z0": "cùng toạ độ sang scene khác, không xoay, qua fit",
    "b0": "cùng toạ độ sang scene khác, dán thô (B0)",
    "self_raw": "chính frame gốc, dán lại y nguyên",
    "self_occ": "chính frame gốc, qua che khuất",
    "self_fit": "chính frame gốc, qua insert.fit (bám đất + che khuất)",
}


# ---------------------------------------------------------------- sinh dữ liệu
def place_z0(d, scene, boxes, g, rng, why):
    """P1 với góc xoay 0: một lần thử duy nhất ở đúng toạ độ cũ."""
    obst = insert.obstacles(scene, g)
    return insert.fit(d, d["pts"].copy(), dict(d["box"]), scene, boxes, g, obst, why, {"dth": 0.0})


def self_arm(val, bank, out, how):
    """Xoá rồi chèn lại MỌI vật trong kho ở chính frame gốc của nó, lần lượt như insert_one."""
    by = {}
    for d in bank:
        fid, k = d["id"].split("#")
        by.setdefault(fid, []).append((int(k), d))
    (out / "points").mkdir(parents=True, exist_ok=True)
    frames, why, dzs, kept = {}, Counter(), [], []
    for fid, fr in val["frames"].items():
        scene = read_pts(val, fr)
        g = core.ground(val, fr, scene, fr["boxes"])       # như insert_one: có bản đồ + lidarseg nếu có
        boxes = [dict(b) for b in fr["boxes"]]
        for k, d in sorted(by.get(fid, []), key=lambda t: t[0]):
            scene = scene[~in_box(scene, d["box"])]          # xoá vật thật
            p, b = d["pts"].copy(), dict(d["box"])
            info = {"dth": 0.0, "dz": 0.0}
            if how == "raw":
                pass
            elif how == "occ":
                ks, ko = occlude(scene, p)
                scene, p = scene[ks], p[ko]
                info["seen"] = round(float(ko.mean()), 3)
            elif how == "fit":
                others = [o for i, o in enumerate(boxes) if i != k and o is not None]
                res = insert.fit(d, p, b, scene, others, g, scene[:0], why, {"dth": 0.0}, free=True)
                if res is None:
                    boxes[k] = None
                    continue
                scene, p, b, info = res
                dzs.append(info["dz"])
            kept.append(len(p) / max(len(d["pts"]), 1))
            scene = np.vstack([scene, p])
            boxes[k] = dict(b, synthetic=True, donor=d["id"], **{kk: v for kk, v in info.items() if kk not in ("free",)})
        boxes = [b for b in boxes if b is not None]
        new_id = f"{fid}__self_{how}"
        rel = f"points/{new_id}.bin"
        scene.astype(np.float32).tofile(out / rel)
        keep, dropped = recount(scene, boxes)
        frames[new_id] = {"bin": rel, "dim": fr.get("dim", 4), "group": fr.get("group"), "source": "synthetic", "parent": fid,
                          "boxes": keep, "dropped": dropped, **{kk: fr[kk] for kk in core.FRAME_KEYS if kk in fr}}
    save_ds({"name": f"self_{how}", "frames": frames, **{kk: val[kk] for kk in core.META_KEYS if kk in val}}, out / "dataset.json")
    st = {"frames": len(frames), "vat": len(kept), "rejects": dict(why), "giu_diem_tb": round(float(np.mean(kept)), 3) if kept else None}
    if dzs:
        a = np.abs(dzs)
        st.update(dz_tb=round(float(np.mean(dzs)), 3), dz_abs_trung_vi=round(float(np.median(a)), 3),
                  dz_abs_p90=round(float(np.percentile(a, 90)), 3), dz_tren_10cm=round(float((a > 0.1).mean()), 3))
    return st


def gen():
    ds = load_ds(DS)
    frames = {f: fr for f, fr in ds["frames"].items() if fr.get("group") in detcheck.VAL}
    save_ds(dict(ds, name="nusc-mini-val", frames=frames), OUT / "real" / "dataset.json")
    val = load_ds(OUT / "real" / "dataset.json")
    bank = insert.build_bank(val)
    print(f"{len(frames)} frame val, kho {len(bank)} vật: {dict(Counter(d['box']['label'] for d in bank))}", flush=True)
    stats = {}
    for how in ("raw", "occ", "fit"):
        stats[f"self_{how}"] = self_arm(val, bank, OUT / f"self_{how}", how)
        print(f"self_{how}:", stats[f"self_{how}"], flush=True)
    orig = insert.place_p1
    for s in SEEDS:
        for mode, name in (("p1", "p1"), ("b0", "b0"), ("p1", "z0")):
            insert.place_p1 = place_z0 if name == "z0" else orig
            st = insert.run(val, OUT / f"{name}_s{s}", mode, K, s, bank=bank)
            stats[f"{name}_s{s}"] = {"inserted": st["inserted"], "rejects": st["rejects"]}
            print(f"seed {s} {name}: {st['inserted']} vật, loại {st['rejects']}", flush=True)
    insert.place_p1 = orig
    (W / "e7_gen_stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------------------------------------------------------- chấm
def arms_of(fam):
    if fam.startswith("self_"):
        return [OUT / fam]
    return [OUT / f"{fam}_s{s}" for s in SEEDS]


def pairs_full(real_arm, real_rows, arm, arm_rows):
    """Như detcheck.pairs nhưng giữ id frame để lấy lại mọi detection quanh hộp."""
    out = []
    for (fid, i), r in arm_rows.items():
        b = r["b"]
        if not b.get("synthetic") or not detcheck.ok(r):
            continue
        dfid, k = b["donor"].split("#")
        d = real_rows[dfid, int(k)]
        if detcheck.ok(d):
            out.append({"label": b["label"], "donor": b["donor"], "ins": r["det"], "don": d["det"], "b": b, "db": d["b"],
                        "keep": r["n"] / d["n"], "ins_dets": arm["dets"][fid], "don_dets": real_arm["dets"][dfid]})
    return out


def best_cand(b, dets, dist=2.0, smin=0.1):
    """Detection cùng lớp, score ≥ smin, tâm BEV ≤ dist có score cao nhất: (score, lệch tâm) hoặc None."""
    c = [(d[7], math.hypot(d[0] - b["x"], d[1] - b["y"])) for d in dets if d[8] == b["label"] and d[7] >= smin]
    c = [t for t in c if t[1] <= dist]
    return max(c) if c else None


def reason(b, dets, thr=detcheck.MAIN):
    """Lý do một vật trượt ngưỡng chính mà vẫn đạt ngưỡng nới."""
    c = best_cand(b, dets)
    if c is None:
        return "không có ứng viên"
    s, e = c
    if s >= thr[0] and e <= thr[1]:
        return "bị detection khác giành"   # ghép tham lam: hộp gần hơn lấy mất detection
    if s >= thr[0]:
        return "lệch tâm > 1 m"
    if e <= thr[1]:
        return "score < 0,3"
    return "cả hai"


REASONS = ["score < 0,3", "lệch tâm > 1 m", "cả hai", "bị detection khác giành", "không có ứng viên"]


def ratio_row(name, ps):
    n = len(ps)
    a = sum(p["ins"] is not None for p in ps)
    b = sum(p["don"] is not None for p in ps)
    ci = detcheck.diff_ci(ps)
    return {"nhom": name, "n_cap": n, "n_vat_nguon": len({p["donor"] for p in ps}),
            "recall_nguon": round(b / n, 3) if n else None, "recall_chen": round(a / n, 3) if n else None,
            "ti_le": round(a / b, 3) if b else None,
            "hieu": round(ci[0], 3) if ci else None, "ci_lo": round(ci[1], 3) if ci else None, "ci_hi": round(ci[2], 3) if ci else None}


def groups(ps):
    car = [p for p in ps if p["label"] == "car"]
    return [("mọi lớp", ps), ("ô tô", car), ("ô tô 0–20 m", [p for p in car if rng_m(p["b"]) < 20]),
            ("ô tô 20–50 m", [p for p in car if 20 <= rng_m(p["b"]) < 50]),
            ("người đi bộ 20–50 m", [p for p in ps if p["label"] == "pedestrian" and 20 <= rng_m(p["b"]) < 50])]


def ana():
    real_arm = detcheck.load(OUT / "real")
    loaded = {}
    def L_(d):
        if d not in loaded:
            loaded[d] = detcheck.load(d)
        return loaded[d]
    ratios, breakdown, quality = [], [], []
    for fam in FAMILIES:
        dirs = [d for d in arms_of(fam) if (d / "dets.json").exists()]
        if not dirs:
            print("thiếu", fam); continue
        for thr in (detcheck.MAIN, *detcheck.ALT):
            rr = detcheck.rows(real_arm, *thr)[0]
            ps = []
            for d in dirs:
                a = L_(d)
                ps += pairs_full(real_arm, rr, a, detcheck.rows(a, *thr)[0])
            for name, g in groups(ps):
                ratios.append({"nhanh": fam, "nguong": f"{thr[0]}/{thr[1]}m", **ratio_row(name, g)})
            if thr != detcheck.MAIN:
                continue
            # (1) tách lý do trượt, ô tô 20–50 m: so với ngưỡng nới (0,1 / 2 m)
            rl = detcheck.rows(real_arm, *detcheck.ALT[0])[0]
            loose = {}
            for d in dirs:
                a = L_(d)
                for p in pairs_full(real_arm, rl, a, detcheck.rows(a, *detcheck.ALT[0])[0]):
                    loose[(p["donor"], p["b"]["x"], p["b"]["y"], id(p["ins_dets"]))] = p
            far = [p for p in ps if p["label"] == "car" and 20 <= rng_m(p["b"]) < 50]
            # hiệu score theo cặp (cùng vật nguồn): score ứng viên vật chèn − vật nguồn (không có ứng viên = 0)
            ds_ = [(best_cand(p["b"], p["ins_dets"]) or (0.0, 9))[0] - (best_cand(p["db"], p["don_dets"]) or (0.0, 9))[0] for p in far]
            hieu = round(float(np.median(ds_)), 3) if ds_ else None
            for side, key, bkey, dkey in (("vật chèn", "ins", "b", "ins_dets"), ("vật nguồn", "don", "db", "don_dets")):
                c = Counter()
                for p in far:
                    lp = loose.get((p["donor"], p["b"]["x"], p["b"]["y"], id(p["ins_dets"])))
                    if p[key] is not None:
                        c["đạt ngưỡng chính"] += 1
                    elif lp is not None and lp[key] is not None:
                        c[reason(p[bkey], p[dkey])] += 1
                    else:
                        c["trượt cả ngưỡng nới"] += 1
                breakdown.append({"nhanh": fam, "ben": side, "n": len(far), **{r: c[r] for r in ["đạt ngưỡng chính", *REASONS, "trượt cả ngưỡng nới"]}})
                cands = [best_cand(p[bkey], p[dkey]) for p in far]
                cands = [t for t in cands if t]
                quality.append({"nhanh": fam, "ben": side, "n": len(far), "co_ung_vien": len(cands),
                                "score_trung_vi": round(float(np.median([t[0] for t in cands])), 3) if cands else None,
                                "lech_tam_trung_vi_m": round(float(np.median([t[1] for t in cands])), 3) if cands else None,
                                "score_duoi_0_3": sum(t[0] < 0.3 for t in cands), "lech_tren_1m": sum(t[1] > 1 for t in cands),
                                "hieu_score_cap_trung_vi": hieu})
    for name, rows in (("e7_ti_le.csv", ratios), ("e7_ly_do.csv", breakdown), ("e7_chat_luong.csv", quality)):
        if rows:
            with open(W / name, "w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0]))
                w.writeheader(); w.writerows(rows)
    stats = json.loads((W / "e7_gen_stats.json").read_text()) if (W / "e7_gen_stats.json").exists() else {}
    L = ["# E7: bối cảnh hay khâu xử lý điểm (ô tô chèn 20–50 m)", "",
         "PointPillars-FPN, scene-0103 + scene-0916, ngưỡng chính score 0,3 / ghép 1 m. Tỉ lệ = recall chèn / recall nguồn.", "",
         "## Tỉ lệ theo nhánh (ngưỡng chính)", "", "| Nhánh | Mô tả | Nhóm | Cặp | Nguồn | Chèn | Tỉ lệ | Hiệu (95%) |", "|---|---|---|---|---|---|---|---|"]
    for r in ratios:
        if r["nguong"] == "0.3/1.0m" and r["n_cap"]:
            L.append(f"| {r['nhanh']} | {FAMILIES[r['nhanh']]} | {r['nhom']} | {r['n_cap']} | {r['recall_nguon']:.0%} | {r['recall_chen']:.0%} | "
                     f"{r['ti_le']} | {r['hieu']:+.2f} ({r['ci_lo']:+.2f} … {r['ci_hi']:+.2f}) |")
    L += ["", "## Ô tô 20–50 m theo ngưỡng", "", "| Nhánh | 0,3/1 m | 0,1/2 m | 0,5/0,5 m |", "|---|---|---|---|"]
    for fam in FAMILIES:
        cell = {r["nguong"]: r for r in ratios if r["nhanh"] == fam and r["nhom"] == "ô tô 20–50 m"}
        if cell:
            f = lambda t: f"{cell[t]['recall_nguon']:.0%} → {cell[t]['recall_chen']:.0%} ({cell[t]['ti_le']})" if t in cell and cell[t]["n_cap"] else "–"
            L.append(f"| {fam} | {f('0.3/1.0m')} | {f('0.1/2.0m')} | {f('0.5/0.5m')} |")
    L += ["", "## (1) Vì sao trượt ngưỡng chính (ô tô 20–50 m)", "",
          "Ứng viên = detection ô tô score ≥ 0,1, tâm ≤ 2 m, lấy cái score cao nhất.", "",
          "| Nhánh | Bên | Cặp | Đạt chính | " + " | ".join(REASONS) + " | Trượt cả ngưỡng nới |", "|---|---|---|---|" + "---|" * (len(REASONS) + 1)]
    for r in breakdown:
        L.append(f"| {r['nhanh']} | {r['ben']} | {r['n']} | {r['đạt ngưỡng chính']} | " + " | ".join(str(r[x]) for x in REASONS) + f" | {r['trượt cả ngưỡng nới']} |")
    L += ["", "| Nhánh | Bên | Có ứng viên | Score trung vị | Lệch tâm trung vị (m) | Score < 0,3 | Lệch > 1 m | Hiệu score theo cặp (trung vị) |",
          "|---|---|---|---|---|---|---|---|"]
    for r in quality:
        L.append(f"| {r['nhanh']} | {r['ben']} | {r['co_ung_vien']}/{r['n']} | {r['score_trung_vi']} | {r['lech_tam_trung_vi_m']} | "
                 f"{r['score_duoi_0_3']} | {r['lech_tren_1m']} | {r.get('hieu_score_cap_trung_vi', '')} |")
    L += ["", "## Thống kê sinh dữ liệu", "", "```", json.dumps({k: v for k, v in stats.items() if k.startswith("self") or k.endswith("_s42")}, ensure_ascii=False, indent=1), "```"]
    (W / "E7_KET_QUA.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "gen":
        gen()
    elif cmd == "det":
        detcheck.det(OUT, None, CKPT, "cuda:0")
    elif cmd == "ana":
        ana()
