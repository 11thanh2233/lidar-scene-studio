"""qc.py — kiểm nhãn người gán (không chèn gì): tìm hộp lơ lửng, chìm, chồng, rỗng, sai kích thước, lật hướng.

  python -I qc.py --ds data/nusc.json --out out_qc                 # dataset.json của adapters.py
  python -I qc.py --zip task.zip annotations.zip --out out_qc     # zip CVAT 3D + nhãn Datumaro 3D, như bản web đọc

Ra: qc.csv (mỗi hộp một dòng), qc.md (tóm tắt), qc.html (frame xếp theo số cờ, để duyệt).
Từ validate.check(real=True) chỉ giữ E3 (trong 30 m) và E5. Không giữ E1, E2, W5, W7, W8: với nhãn thật đó là
cảnh bình thường (người đứng sát nhau, xe đỗ trên vỉa hè, vật ở xa ít điểm), không phải lỗi gán nhãn.
  E3_float / E3_sink  đáy hộp cao/thấp hơn mặt đất ước lượng; chỉ tính trong 30 m vì xa hơn mặt đất ước lượng kém
  E5_empty    hộp không có điểm LiDAR nào nhìn thấy (nuScenes cố ý giữ loại này: gán từ camera)
  Q1_size     dài/rộng/cao (thang log) lệch khỏi trung vị của lớp quá 6 MAD và quá 2 lần (lớp có ≥ 8 hộp)
  Q2_dup      hai hộp cùng lớp gần như trùng nhau (tâm cách < 0,5 m và chồng nhau trên BEV)
  Q3_flip     cùng một vật (track/inst) ở hai frame liền nhau mà hướng nhảy > 150°
  Q4_resize   cùng một vật ở hai frame liền nhau mà dài/rộng/cao đổi > 20%
Cờ chỉ là gợi ý cho người duyệt: E3 trên nhãn thật có mức báo nhầm nền (README mục 3).
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # để chạy được với python3 -I

import argparse
import csv
import html
import math
from collections import Counter, defaultdict

import numpy as np

import validate
from core import bev_overlap, load_ds

DIMS = ("length", "width", "height")
MAD_K, MIN_CLASS, SIZE_X = 6.0, 8, 2.0
KEEP, E3_MAX_M = ("E3_float", "E3_sink", "E5_empty"), 30.0
DUP_M, FLIP, RESIZE = 0.5, math.radians(150), 0.20


def size_flags(ds) -> dict:
    """{(frame, idx): [Q1_size]} theo trung vị và MAD của từng lớp."""
    by = defaultdict(list)
    for fid, fr in ds["frames"].items():
        for i, b in enumerate(fr["boxes"]):
            by[b["label"]].append((fid, i, [b[d] for d in DIMS]))
    out = defaultdict(list)
    for rows in by.values():
        if len(rows) < MIN_CLASS:
            continue
        v = np.log(np.maximum([r[2] for r in rows], 0.01))
        med = np.median(v, 0)
        # ponytail: sàn "gấp 2 lần" vì lớp như barrier có độ dài thật sự rất khác nhau (P5–P95: 1,9–3,3 m trên nuScenes mini)
        lim = np.maximum(MAD_K * np.median(np.abs(v - med), 0) * 1.4826, math.log(SIZE_X))
        for (fid, i, _), bad in zip(rows, (np.abs(v - med) > lim).any(1)):
            if bad:
                out[fid, i].append("Q1_size")
    return out


def dup_flags(ds) -> dict:
    out = defaultdict(list)
    for fid, fr in ds["frames"].items():
        bs = fr["boxes"]
        for i in range(len(bs)):
            for j in range(i + 1, len(bs)):
                a, b = bs[i], bs[j]
                if a["label"] == b["label"] and math.hypot(a["x"] - b["x"], a["y"] - b["y"]) < DUP_M and bev_overlap(a, b):
                    out[fid, j].append("Q2_dup")
    return out


def track_flags(ds) -> dict:
    """Q3/Q4 giữa hai frame liền nhau của cùng chuỗi (group/seq, xếp theo ts rồi tên)."""
    seqs = defaultdict(list)
    for fid, fr in ds["frames"].items():
        seqs[fr.get("seq", fr.get("group"))].append(fid)
    out = defaultdict(list)
    for fids in seqs.values():
        fids.sort(key=lambda f: (ds["frames"][f].get("ts", 0), f))
        last = {}
        for fid in fids:
            for i, b in enumerate(ds["frames"][fid]["boxes"]):
                tid = b.get("track", b.get("inst"))
                if tid is None:
                    continue
                if tid in last:
                    p = last[tid]
                    if abs((b["yaw"] - p["yaw"] + math.pi) % (2 * math.pi) - math.pi) > FLIP:
                        out[fid, i].append("Q3_flip")
                    if any(abs(b[d] - p[d]) > RESIZE * p[d] for d in DIMS):
                        out[fid, i].append("Q4_resize")
                last[tid] = b
    return out


def run(ds) -> list[dict]:
    rows, _ = validate.check(ds, real=True)
    extra = defaultdict(list)
    for f in (size_flags(ds), dup_flags(ds), track_flags(ds)):
        for k, v in f.items():
            extra[k] += v
    for r in rows:
        b = ds["frames"][r["scene"]]["boxes"][r["idx"]]
        codes = [c for c in r["codes"].split() if c in KEEP and (c == "E5_empty" or r["dist_m"] <= E3_MAX_M)]
        codes += extra.get((r["scene"], r["idx"]), [])
        r.update(codes=" ".join(codes), **{d: round(b[d], 2) for d in DIMS}, track=b.get("track", b.get("inst", "")))
    return rows


def write(rows: list[dict], out: Path):
    out.mkdir(parents=True, exist_ok=True)
    with (out / "qc.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    n = len(rows)
    count = Counter(c for r in rows for c in r["codes"].split())
    flagged = sum(bool(r["codes"]) for r in rows)
    md = [f"# QC nhãn: {n} hộp, {flagged} hộp có cờ ({flagged / max(n, 1):.1%})", "", "| Cờ | Số hộp | Tỉ lệ |", "|---|---|---|"]
    md += [f"| {c} | {k} | {k / n:.1%} |" for c, k in sorted(count.items())]
    (out / "qc.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    by = defaultdict(list)
    for r in rows:
        if r["codes"]:
            by[r["scene"]].append(r)
    body = []
    for fid, rs in sorted(by.items(), key=lambda kv: -len(kv[1])):
        trs = "".join(f"<tr><td>{r['idx']}</td><td>{html.escape(str(r['label']))}</td><td>{r['dist_m']}</td>"
                      f"<td>{r['length']} × {r['width']} × {r['height']}</td><td>{r['n_visible']}</td>"
                      f"<td>{r['ground_gap_m']}</td><td>{html.escape(r['codes'])}</td></tr>" for r in rs)
        body.append(f"<h2>{html.escape(fid)} ({len(rs)})</h2><table><tr><th>#</th><th>Lớp</th><th>Cách xe (m)</th>"
                    f"<th>D × R × C (m)</th><th>Điểm thấy</th><th>Hở đất (m)</th><th>Cờ</th></tr>{trs}</table>")
    summary = "".join(f"<li>{c}: {k}</li>" for c, k in sorted(count.items()))
    (out / "qc.html").write_text(
        "<!doctype html><meta charset=utf-8><title>QC nhãn</title><style>body{font:14px system-ui;margin:2em}"
        "table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:2px 8px;text-align:left}</style>"
        f"<h1>QC nhãn: {flagged}/{n} hộp có cờ</h1><ul>{summary}</ul>{''.join(body)}", encoding="utf-8")


def open_zip(paths: list[Path]) -> dict:
    import webapi  # dùng chung bộ đọc zip CVAT 3D với bản web, không chép lại
    webapi.open_dataset([(p.name, str(p)) for p in paths])
    return webapi.S["ds"]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--ds", type=Path, help="dataset.json")
    src.add_argument("--zip", type=Path, nargs="+", help="zip xuất từ CVAT (point cloud + nhãn Datumaro 3D)")
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    rows = run(load_ds(a.ds) if a.ds else open_zip(a.zip))
    if not rows:
        sys.exit("Không có hộp nào để kiểm.")
    write(rows, a.out)
    print((a.out / "qc.md").read_text(encoding="utf-8"))
