"""detcheck.py — phép thử không cần train: detector pretrained nuScenes có thấy vật chèn như thấy vật thật không.

Checker (validate.py) chấm vị trí bằng luật do chính tool đặt ra. Ở đây người chấm là một mô hình tool chưa từng
đụng tới: PointPillars-FPN của MMDetection3D, train trên split train của nuScenes. Chỉ dùng 2 scene của bản mini
thuộc split val (scene-0103, scene-0916) làm cả scene đích lẫn kho vật nguồn, nên detector chưa từng thấy điểm nào.

Phép so chính là so CẶP: mỗi vật chèn là điểm của một vật thật (vật nguồn) xoay quanh cảm biến sang scene khác.
Detector tìm ra vật nguồn ở chỗ cũ với tỉ lệ bao nhiêu thì cũng phải tìm ra vật chèn với tỉ lệ gần bằng thế.
Kém hẳn = tool làm hỏng vật (điểm, hộp, hoặc bối cảnh). Bẫy (float, sink, overlap, off_road) cho biết phép thử
nhạy tới đâu với lỗi cố ý.

  python3 -I detcheck.py gen   --ds data/nusc.json --out out_det        # sinh P1, B0, bẫy; 5 seed; ~2 phút
  ../../../.venv-mmdet3d/bin/python detcheck.py det --out out_det --ckpt ../../../mmdet3d-ckpt/pp_fpn_nus.pth   # cần mmdet3d
  python3 -I detcheck.py score --out out_det                             # out_det/report.md
gen --min-vis 1 tắt bộ lọc mức lộ của kho vật (insert.MIN_VIS): nhánh "trước khi lọc", bảng tách theo mức lộ của vật nguồn.

Giới hạn: detector nhận một sweep (nó được train với 10 sweep gộp) nên recall tuyệt đối thấp hơn số công bố;
vật nguồn và vật chèn chịu cùng điều kiện đó. Lớp chỉ có ở dạng mô hình 3D (bò, trâu) không đo được.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # để chạy được với python3 -I

import argparse
import csv
import json
import math
from collections import Counter

import numpy as np

import insert
import validate
from core import MIN_PTS, in_box, load_ds, read_pts, rng_m, save_ds, wilson

VAL = ("scene-0103", "scene-0916")  # mini_val của nuScenes: nằm trong split val, detector không train trên chúng
RANGE = 50.0                         # detector chỉ nhìn ±50 m; lấy vòng tròn nội tiếp
MAIN = (0.3, 1.0)                    # ngưỡng điểm số, khoảng cách tâm BEV tối đa (m) để tính là tìm ra
ALT = ((0.1, 2.0), (0.5, 0.5))       # lỏng hơn và chặt hơn, để thấy kết luận không phụ thuộc ngưỡng
GROUPS = {"car": "ô tô", "pedestrian": "người đi bộ", "barrier": "rào chắn, cọc tiêu", "traffic_cone": "rào chắn, cọc tiêu"}
CFG = "pointpillars/pointpillars_hv_fpn_sbn-all_8xb4-2x_nus-3d.py"


# ---------------------------------------------------------------- 1. sinh dữ liệu
def gen(ds_path: Path, out: Path, seeds: list[int], k: int, min_vis: int = insert.MIN_VIS) -> None:
    ds = load_ds(ds_path)
    frames = {f: fr for f, fr in ds["frames"].items() if fr.get("group") in VAL}
    save_ds(dict(ds, name="nusc-mini-val", frames=frames), out / "real" / "dataset.json")
    val = load_ds(out / "real" / "dataset.json")
    bank = insert.build_bank(val, min_vis=min_vis)  # kho vật chỉ gồm 2 scene val; insert_one không lấy vật cùng scene với scene đích
    print(f"{len(frames)} frame val, kho {len(bank)} vật: {dict(Counter(d['box']['label'] for d in bank))}")
    for s in seeds:
        for mode in ("p1", "b0"):
            st = insert.run(val, out / f"{mode}_s{s}", mode, k, s, bank=bank)
            print(f"seed {s} {mode}: {st['inserted']} vật / {st['scenes']} scene")
        print(f"seed {s} bẫy:", dict(validate.make_traps(load_ds(out / f"p1_s{s}" / "dataset.json"), out / f"traps_s{s}", s)))


# ---------------------------------------------------------------- 2. chạy detector (venv mmdet3d)
def det(out: Path, cfg: str | None, ckpt: Path, device: str) -> None:
    import time

    import mmdet3d
    import torch
    from mmdet3d.apis import init_model
    from mmdet3d.structures import Box3DMode, Det3DDataSample, LiDARInstance3DBoxes

    cfg = cfg or str(Path(mmdet3d.__file__).parent / ".mim" / "configs" / CFG)
    model = init_model(cfg, str(ckpt), device=device)
    names = model.dataset_meta["classes"]
    for dsp in sorted(out.glob("*/dataset.json")):
        dst = dsp.with_name("dets.json")
        if dst.exists():
            continue
        ds, res, t0 = load_ds(dsp), {}, time.perf_counter()
        for fid, fr in ds["frames"].items():
            p = read_pts(ds, fr)[:, :4].copy()
            p[:, 3] = 0.0  # cấu hình nuScenes của mmdet3d: x, y, z, Δt (không dùng intensity); một sweep nên Δt = 0
            sample = Det3DDataSample(metainfo=dict(box_type_3d=LiDARInstance3DBoxes, box_mode_3d=Box3DMode.LIDAR))
            with torch.no_grad():
                r = model.test_step(dict(inputs=dict(points=[torch.from_numpy(p).to(device)]), data_samples=[sample]))[0]
            r = r.pred_instances_3d
            b = r.bboxes_3d.tensor.cpu().numpy()  # x, y, z đáy, dx, dy, dz, yaw, vx, vy
            res[fid] = [[*(round(float(v), 3) for v in bb[:7]), round(float(s), 4), names[int(c)]]
                        for bb, s, c in zip(b, r.scores_3d.cpu().numpy(), r.labels_3d.cpu().numpy()) if s >= 0.05]
        dst.write_text(json.dumps(res))
        print(f"{dsp.parent.name}: {len(res)} frame, {time.perf_counter() - t0:.0f} s", flush=True)


# ---------------------------------------------------------------- 3. chấm
def match(boxes: list[dict], dets: list, thr: float, dist: float):
    """Ghép tham lam theo điểm số như nuScenes: mỗi detection (score ≥ thr) nhận hộp cùng lớp chưa ghép gần nhất
    trong `dist` m tính theo tâm BEV. Trả (detection của từng hộp hoặc None, số detection không ghép được)."""
    got, fp = [None] * len(boxes), 0
    for d in sorted((d for d in dets if d[7] >= thr), key=lambda d: -d[7]):
        best, bd = None, dist
        for i, b in enumerate(boxes):
            r = math.hypot(b["x"] - d[0], b["y"] - d[1])
            if got[i] is None and b["label"] == d[8] and r <= bd:
                best, bd = i, r
        if best is None:
            fp += 1
        else:
            got[best] = d
    return got, fp


def load(d: Path) -> dict:
    """Một nhánh: dataset, detection, và số điểm thật sự nằm trong từng hộp (đếm lại trên file điểm của nhánh đó)."""
    ds = load_ds(d / "dataset.json")
    n = {fid: [int(in_box(read_pts(ds, fr), b).sum()) for b in fr["boxes"]] for fid, fr in ds["frames"].items()}
    return {"ds": ds, "dets": json.loads((d / "dets.json").read_text()), "n": n}


def rows(arm: dict, thr: float, dist: float):
    """{(frame, thứ tự hộp): dict(b, n, det, parent)} và {frame: số detection thừa}."""
    out, fps = {}, {}
    for fid, fr in arm["ds"]["frames"].items():
        got, fps[fid] = match(fr["boxes"], arm["dets"][fid], thr, dist)
        for i, (b, d) in enumerate(zip(fr["boxes"], got)):
            out[fid, i] = {"b": b, "n": arm["n"][fid][i], "det": d, "parent": fr.get("parent", fid)}
    return out, fps


def ok(r: dict) -> bool:
    return r["n"] >= MIN_PTS and rng_m(r["b"]) < RANGE


def pct(k: int, n: int) -> str:
    if not n:
        return "– (0)"
    lo, hi = wilson(k, n)
    return f"{100 * k / n:.0f}% ({k}/{n}; {100 * lo:.0f}–{100 * hi:.0f}%)"


def pairs(real: dict, arms: list[dict]) -> list[dict]:
    """Mỗi vật chèn đi với vật nguồn của nó ở frame gốc."""
    out = []
    for arm in arms:
        for r in arm.values():
            b = r["b"]
            if not b.get("synthetic") or not ok(r):
                continue
            fid, k = b["donor"].split("#")
            d = real[fid, int(k)]
            if ok(d):
                out.append({"label": b["label"], "donor": b["donor"], "ins": r["det"], "don": d["det"], "b": b, "db": d["b"],
                            "keep": r["n"] / d["n"]})
    return out


def diff_ci(ps: list[dict], seed: int = 0, n_boot: int = 2000):
    """Hiệu recall (vật chèn − vật nguồn), khoảng 95% bằng bootstrap theo vật nguồn: một vật nguồn được chèn nhiều lần,
    các lần đó không độc lập."""
    if not ps:
        return None
    ids = {p["donor"] for p in ps}
    idx = {d: i for i, d in enumerate(sorted(ids))}
    m = np.zeros((len(idx), 3))  # mỗi vật nguồn: số lần chèn, số lần vật chèn được tìm ra, số lần × (vật nguồn được tìm ra)
    for p in ps:
        m[idx[p["donor"]]] += (1, p["ins"] is not None, p["don"] is not None)
    s = m[np.random.default_rng(seed).integers(len(m), size=(n_boot, len(m)))].sum(1)
    d = (s[:, 1] - s[:, 2]) / s[:, 0]
    return float((m[:, 1].sum() - m[:, 2].sum()) / m[:, 0].sum()), float(np.percentile(d, 2.5)), float(np.percentile(d, 97.5))


def pair_row(name: str, ps: list[dict]) -> str:
    n, a, b = len(ps), sum(p["ins"] is not None for p in ps), sum(p["don"] is not None for p in ps)
    only_don = sum(p["don"] is not None and p["ins"] is None for p in ps)
    only_ins = sum(p["don"] is None and p["ins"] is not None for p in ps)
    ci = diff_ci(ps)
    d = f"{100 * ci[0]:+.0f} ({100 * ci[1]:+.0f} … {100 * ci[2]:+.0f})" if ci else "–"
    return f"| {name} | {n} | {len({p['donor'] for p in ps})} | {pct(b, n)} | {pct(a, n)} | {d} | {only_don} / {only_ins} |"


def quality(dets_boxes: list) -> str:
    """Trung vị điểm số, sai số tâm (m), sai số góc (độ, bỏ qua lật 180°) của các vật được tìm ra."""
    if not dets_boxes:
        return "– | – | –"
    sc = [d[7] for d, _ in dets_boxes]
    ce = [math.hypot(d[0] - b["x"], d[1] - b["y"]) for d, b in dets_boxes]
    ye = [abs((d[6] - b["yaw"] + math.pi / 2) % math.pi - math.pi / 2) for d, b in dets_boxes if b["label"] in ("car", "truck", "bus")]
    return f"{np.median(sc):.2f} | {np.median(ce):.2f} | {math.degrees(np.median(ye)):.1f}" if ye else f"{np.median(sc):.2f} | {np.median(ce):.2f} | –"


def score(out: Path) -> str:
    real_arm = load(out / "real")
    arms = {d.name: load(d) for d in sorted(out.iterdir()) if d.name != "real" and (d / "dets.json").exists()}
    of = lambda kind: [a for name, a in arms.items() if name.startswith(kind + "_")]
    seeds = len(of("p1"))
    L = [f"# Detector pretrained có thấy vật chèn như vật thật không — {len(real_arm['ds']['frames'])} frame val × {seeds} seed", "",
         "PointPillars-FPN (MMDetection3D, train trên split train của nuScenes), một sweep, CPU. Scene đích và vật nguồn đều lấy từ "
         f"{', '.join(VAL)} (split val). Tìm ra = có detection cùng lớp, điểm số ≥ {MAIN[0]}, tâm BEV lệch ≤ {MAIN[1]} m. "
         f"Chỉ tính vật có ≥ {MIN_PTS} điểm và trong {RANGE:.0f} m. Ngoặc đơn: khoảng Wilson 95%.", ""]

    real, real_fp = rows(real_arm, *MAIN)
    L += ["## 1. Detector trên vật thật của 2 scene val (mốc)", "", "| Lớp | Tìm ra |", "|---|---|"]
    elig = [r for r in real.values() if ok(r)]
    for lab, n in Counter(r["b"]["label"] for r in elig).most_common():
        L.append(f"| {lab} | {pct(sum(r['det'] is not None for r in elig if r['b']['label'] == lab), n)} |")
    L += [f"| **tất cả** | {pct(sum(r['det'] is not None for r in elig), len(elig))} |", "",
          f"Detection thừa: {np.mean(list(real_fp.values())):.1f} mỗi frame.", ""]

    res = {"real_recall": [sum(r["det"] is not None for r in elig), len(elig)], "pairs": {}}
    L += ["## 2. So cặp: vật chèn với chính vật nguồn của nó", "",
          "| Nhánh, nhóm | Vật chèn | Vật nguồn khác nhau | Vật nguồn được tìm ra (ở frame gốc) | Vật chèn được tìm ra | Hiệu, điểm % (95%) "
          "| Chỉ nguồn / chỉ chèn |", "|---|---|---|---|---|---|---|"]
    P = {}
    for kind, title in (("p1", "P1"), ("b0", "B0")):
        P[kind] = ps = pairs(real, [rows(a, *MAIN)[0] for a in of(kind)])
        L.append(pair_row(f"**{title}, tất cả**", ps))
        for g in ("ô tô", "người đi bộ", "rào chắn, cọc tiêu", "lớp còn lại"):
            L.append(pair_row(f"{title}, {g}", [p for p in ps if GROUPS.get(p["label"], "lớp còn lại") == g]))
        if kind == "p1":
            L.append(pair_row("P1, còn ≥ 90% số điểm của vật nguồn", [p for p in ps if p["keep"] >= 0.9]))
            L.append(pair_row("P1, mất > 10% số điểm vì che khuất", [p for p in ps if p["keep"] < 0.9]))
            for lo, hi in ((5, 50), (50, 10 ** 9)):
                L.append(pair_row(f"P1, ô tô {lo}–{hi - 1} điểm" if hi < 10 ** 9 else f"P1, ô tô ≥ {lo} điểm",
                                  [p for p in ps if p["label"] == "car" and lo <= p["b"]["n_pts"] < hi]))
        ci = diff_ci(ps)
        res["pairs"][kind] = {"n": len(ps), "donor": sum(p["don"] is not None for p in ps),
                              "inserted": sum(p["ins"] is not None for p in ps), "diff_ci95": ci}
    L += ["", "Hiệu: bootstrap theo vật nguồn (2.000 lần). \"Chỉ nguồn / chỉ chèn\" = số cặp mà chỉ một bên được tìm ra.", "",
          "Cùng phép so với ngưỡng khác (tất cả các lớp):", "", "| Ngưỡng điểm số, khoảng cách | P1: nguồn → chèn | B0: nguồn → chèn |", "|---|---|---|"]
    for thr, dist in (MAIN, *ALT):
        rr = rows(real_arm, thr, dist)[0]
        cell = []
        for kind in ("p1", "b0"):
            ps = pairs(rr, [rows(a, thr, dist)[0] for a in of(kind)])
            n = len(ps)
            a, b = sum(p["ins"] is not None for p in ps), sum(p["don"] is not None for p in ps)
            cell.append(f"{100 * b / n:.0f}% → {100 * a / n:.0f}% (n = {n})")
        L.append(f"| ≥ {thr}, ≤ {dist} m | {cell[0]} | {cell[1]} |")

    car = [p for p in P["p1"] if p["label"] == "car"]
    v = lambda p: p["db"].get("vis", 4)  # visibility của nuScenes: phần vật nguồn lộ ra ở frame gốc, 1 = 0–40% … 4 = 80–100%
    L += ["", "### P1 theo khoảng cách và theo mức lộ của vật nguồn ở frame gốc", "",
          "| P1, nhóm | Vật chèn | Vật nguồn khác nhau | Vật nguồn được tìm ra | Vật chèn được tìm ra | Hiệu, điểm % (95%) | Chỉ nguồn / chỉ chèn |",
          "|---|---|---|---|---|---|---|"]
    for lo, hi in ((0, 20), (20, RANGE)):
        L.append(pair_row(f"ô tô, {lo}–{hi:.0f} m", [p for p in car if lo <= rng_m(p["b"]) < hi]))
        L.append(pair_row(f"người đi bộ, {lo}–{hi:.0f} m", [p for p in P["p1"] if p["label"] == "pedestrian" and lo <= rng_m(p["b"]) < hi]))
    if any(v(p) < 4 for p in P["p1"]):  # kho vật chưa lọc (gen --min-vis 1)
        for k, name in ((1, "0–40%"), (2, "40–60%"), (3, "60–80%"), (4, "80–100%")):
            L.append(pair_row(f"ô tô, lộ {name}", [p for p in car if v(p) == k]))
        L += [pair_row("ô tô, lộ 80–100%, 0–20 m", [p for p in car if v(p) == 4 and rng_m(p["b"]) < 20]),
              pair_row("ô tô, lộ 80–100%, 20–50 m", [p for p in car if v(p) == 4 and rng_m(p["b"]) >= 20]),
              pair_row("người đi bộ, lộ 80–100%", [p for p in P["p1"] if p["label"] == "pedestrian" and v(p) == 4]),
              pair_row("người đi bộ, lộ dưới 80%", [p for p in P["p1"] if p["label"] == "pedestrian" and v(p) < 4]),
              pair_row("**mọi lớp, lộ 80–100%**", [p for p in P["p1"] if v(p) == 4]),
              pair_row("**mọi lớp, lộ dưới 80%**", [p for p in P["p1"] if v(p) < 4])]

    L += ["", "## 3. Hộp detector vẽ ra so với cuboid của tool (các vật được tìm ra ở cả hai bên)", "",
          "| | Điểm số trung vị | Lệch tâm trung vị (m) | Lệch góc trung vị, xe 4 bánh (độ) |", "|---|---|---|---|"]
    both = [p for p in P["p1"] if p["ins"] is not None and p["don"] is not None]
    L += [f"| Vật nguồn ở frame gốc | {quality([(p['don'], p['db']) for p in both])} |",
          f"| Vật chèn P1 | {quality([(p['ins'], p['b']) for p in both])} |", ""]

    L += ["## 4. Vật thật trong scene sau khi chèn (P1)", ""]
    by_ann = {(fid, r["b"]["ann"]): r for (fid, _), r in real.items()}
    before = after = n = 0
    fp_b, fp_a = [], []
    for a in of("p1"):
        ar, afp = rows(a, *MAIN)
        for r in ar.values():
            o = by_ann.get((r["parent"], r["b"].get("ann")))
            if r["b"].get("synthetic") or o is None or not ok(r) or not ok(o):
                continue
            n, before, after = n + 1, before + (o["det"] is not None), after + (r["det"] is not None)
        fp_a += list(afp.values())
        fp_b += [real_fp[a["ds"]["frames"][f]["parent"]] for f in afp]
    L += [f"- Vật thật còn ≥ {MIN_PTS} điểm sau khi chèn: tìm ra {pct(before, n)} trước khi chèn, {pct(after, n)} sau khi chèn.",
          f"- Detection thừa mỗi frame: {np.mean(fp_b):.2f} trước, {np.mean(fp_a):.2f} sau "
          f"(hiệu {np.mean(fp_a) - np.mean(fp_b):+.2f}; mỗi frame thêm {sum(len([b for b in fr['boxes'] if b.get('synthetic')]) for a in of('p1') for fr in a['ds']['frames'].values()) / max(len(fp_a), 1):.1f} vật chèn).", ""]
    res["collateral"] = {"n": n, "before": before, "after": after, "fp_before": float(np.mean(fp_b)), "fp_after": float(np.mean(fp_a))}

    L += ["## 5. Bẫy: phép thử này nhạy với lỗi nào", "",
          "Cùng một vật chèn P1, trước và sau khi bị cố ý làm hỏng (`validate.make_traps`).", "",
          "| Lỗi cố ý | Số vật | Tìm ra trước khi hỏng | Tìm ra sau khi hỏng |", "|---|---|---|---|"]
    trap = Counter()
    for name, a in arms.items():
        if not name.startswith("traps_"):
            continue
        p1 = rows(arms["p1_" + name[6:]], *MAIN)[0]
        tr = rows(a, *MAIN)[0]
        for t in csv.DictReader((out / name / "MANIFEST.csv").open()):
            key = (t["scene"], int(t["idx"]))
            if t["injected"] == "empty" or not ok(p1[key]) or rng_m(tr[key]["b"]) >= RANGE:
                continue
            trap[t["injected"], "n"] += 1
            trap[t["injected"], "before"] += p1[key]["det"] is not None
            trap[t["injected"], "after"] += tr[key]["det"] is not None
    note = {"float": "nâng 0,7 m", "sink": "dìm 0,5 m", "overlap": "dời chồng lên vật thật gần nhất", "off_road": "dời vào giữa vật cản"}
    for kind in note:
        L.append(f"| {kind} ({note[kind]}) | {trap[kind, 'n']} | {pct(trap[kind, 'before'], trap[kind, 'n'])} | {pct(trap[kind, 'after'], trap[kind, 'n'])} |")
    res["traps"] = {k: [trap[k, "before"], trap[k, "after"], trap[k, "n"]] for k in note}
    (out / "summary.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    text = "\n".join(L) + "\n"
    (out / "report.md").write_text(text, encoding="utf-8")
    return text


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gen")
    g.add_argument("--ds", type=Path, required=True, help="dataset.json của nuScenes mini (data/nusc.json)")
    g.add_argument("--seeds", type=int, nargs="+", default=[42, 43, 44, 45, 46])
    g.add_argument("--k", type=int, default=3)
    g.add_argument("--min-vis", type=int, default=insert.MIN_VIS, help="mức lộ tối thiểu của vật nguồn, 1–4 (1 = không lọc)")
    d = sub.add_parser("det")
    d.add_argument("--ckpt", type=Path, required=True)
    d.add_argument("--cfg", help=f"mặc định: configs/{CFG} đi kèm gói mmdet3d")
    d.add_argument("--device", default="cpu")
    s = sub.add_parser("score")
    for p in (g, d, s):
        p.add_argument("--out", type=Path, default=Path("out_det"))
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if a.cmd == "gen":
        gen(a.ds, a.out, a.seeds, a.k, a.min_vis)
    elif a.cmd == "det":
        det(a.out, a.cfg, a.ckpt, a.device)
    else:
        print(score(a.out))
