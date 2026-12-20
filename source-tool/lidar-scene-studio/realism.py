"""realism.py — điểm "trông như thật" của vật chèn: phân loại thật/chèn bằng hồi quy logistic trên vài đặc trưng.

  python -I realism.py train --ds out_nusc/p1/dataset.json --out results/realism
  python -I realism.py score --ds out_nusc/p1/dataset.json --weights results/realism/weights.json --out scores.csv

So vật chèn với vật thật CÙNG frame, cùng lớp, cùng bộ lọc mức lộ với kho vật nguồn (insert.MIN_VIS: vật lộ hẳn sáng gấp
đôi vật bị che một phần, so lẫn thì AUC đo cả chênh lệch chọn mẫu chứ không chỉ lỗi chèn). Mỗi frame lấy tối đa 3 vật thật, chia train/thử
theo cảnh gốc. AUC thử gần 0,5 = khó phân biệt; càng gần 1 = vật chèn có dấu vết rõ, trọng số cho biết dấu vết nào.
Có hai bộ đặc trưng: "appearance" (chỉ hình dạng đám điểm) và "all" (thêm chỗ đặt: khoảng cách, khoảng hở với vật khác),
vì vật chèn bị đặt dồn về gần (README mục 5) nên chỗ đặt tự nó đã là một dấu vết.
Chỉ dùng numpy để có thể chép sang bản web.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # để chạy được với python3 -I

import argparse
import csv
import json
import math
import zlib
from collections import defaultdict

import numpy as np

from core import ground, in_box, load_ds, occlude, read_pts, rng_m
from insert import MIN_VIS

APPEARANCE = ("log_pts", "h_q10", "h_q50", "h_q90", "int_mean", "int_std", "rings_per_m", "shadow", "fill_xy")
PLACEMENT = ("log_range", "gap_m", "near_m")
ALL = APPEARANCE + PLACEMENT
MIN_IN, REAL_PER_FRAME = 5, 3


def features(b: dict, scene: np.ndarray, g, others: list, med_int: float) -> dict | None:
    """Đặc trưng của một hộp trên point cloud đã chèn. None nếu hộp có ít hơn MIN_IN điểm."""
    inside = in_box(scene, b)
    p = scene[inside]
    if len(p) < MIN_IN:
        return None
    keep_s, _ = occlude(scene[~inside], p)
    bottom = b["z"] - b["height"] / 2
    h = (p[:, 2] - bottom) / b["height"]
    q10, q50, q90 = np.quantile(h, [0.1, 0.5, 0.9])
    c, s = math.cos(b["yaw"]), math.sin(b["yaw"])
    lx = (p[:, 0] - b["x"]) * c + (p[:, 1] - b["y"]) * s
    ly = -(p[:, 0] - b["x"]) * s + (p[:, 1] - b["y"]) * c
    r = rng_m(b)
    rings = len(np.unique(p[:, 4])) if p.shape[1] >= 5 else 0
    return {"log_pts": math.log(len(p)), "h_q10": q10, "h_q50": q50, "h_q90": q90,
            "int_mean": float(p[:, 3].mean()) / max(med_int, 1e-6), "int_std": float(p[:, 3].std()) / max(med_int, 1e-6),
            "rings_per_m": rings * r / max(b["height"], 0.1),   # số vòng quét trúng, chuẩn hoá theo góc đứng của vật
            "shadow": float((~keep_s).sum()) / len(p),
            "fill_xy": float(np.ptp(lx) * np.ptp(ly)) / max(b["length"] * b["width"], 1e-6),
            "log_range": math.log(max(r, 1.0)), "gap_m": bottom - float(g.z(b["x"], b["y"])),
            "near_m": min((math.hypot(b["x"] - o["x"], b["y"] - o["y"]) for o in others), default=50.0)}


def collect(ds) -> list[dict]:
    """Mỗi frame chèn: mọi vật chèn + tối đa REAL_PER_FRAME vật thật (trong 50 m) thuộc các lớp có vật chèn."""
    rows = []
    for fid, fr in sorted(ds["frames"].items()):
        syn = [b for b in fr["boxes"] if b.get("synthetic")]
        if not syn:
            continue
        rng = np.random.default_rng(zlib.crc32(fid.encode()))
        labels = {b["label"] for b in syn}
        real = [b for b in fr["boxes"] if not b.get("synthetic") and b["label"] in labels and rng_m(b) < 50
                and b.get("vis", MIN_VIS) >= MIN_VIS]
        real = [real[i] for i in rng.permutation(len(real))[:REAL_PER_FRAME]]
        scene = read_pts(ds, fr)
        parent = read_pts(ds, fr, "parent_bin") if fr.get("parent_bin") else scene
        g = ground(ds, fr, parent, [b for b in fr["boxes"] if not b.get("synthetic")], parent=bool(fr.get("parent_bin")))
        med = float(np.median(scene[:, 3]))
        for b in syn + real:
            f = features(b, scene, g, [o for o in fr["boxes"] if o is not b], med)
            if f:
                rows.append({"frame": fid, "scene": fr.get("group") or fid, "label": b["label"],
                             "synthetic": int(bool(b.get("synthetic"))), **f})
    return rows


def fit(X: np.ndarray, y: np.ndarray, l2: float = 1e-2, steps: int = 3000, lr: float = 0.1):
    """Hồi quy logistic, đặc trưng đã chuẩn hoá, gradient descent đủ bước (dữ liệu nhỏ)."""
    w, b0 = np.zeros(X.shape[1]), 0.0
    for _ in range(steps):
        p = 1 / (1 + np.exp(-(X @ w + b0)))
        w -= lr * (X.T @ (p - y) / len(y) + l2 * w)
        b0 -= lr * float((p - y).mean())
    return w, b0


def auc(score: np.ndarray, y: np.ndarray) -> float:
    """Xác suất một vật chèn bất kỳ có điểm cao hơn một vật thật bất kỳ (Mann–Whitney)."""
    rank = np.argsort(np.argsort(score)) + 1.0
    n1 = int(y.sum())
    return float((rank[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * (len(y) - n1)))


def model(rows: list[dict], names: tuple, test: set) -> dict:
    X = np.array([[r[k] for k in names] for r in rows], float)
    y = np.array([r["synthetic"] for r in rows], float)
    te = np.array([r["scene"] in test for r in rows])
    mu, sd = X[~te].mean(0), X[~te].std(0) + 1e-9
    w, b0 = fit((X[~te] - mu) / sd, y[~te])
    return {"features": list(names), "mean": mu.tolist(), "std": sd.tolist(), "w": w.tolist(), "b": b0,
            "auc_test": round(auc((X[te] - mu) / sd @ w, y[te]), 3), "n_train": int((~te).sum()), "n_test": int(te.sum())}


def prob(m: dict, f: dict) -> float:
    x = (np.array([f[k] for k in m["features"]]) - m["mean"]) / np.array(m["std"])
    return float(1 / (1 + math.exp(-(x @ np.array(m["w"]) + m["b"]))))


def flag(ds, rows: list[dict], m: dict, thr: float = 0.9):
    """Thêm W9_unreal vào các dòng checks của validate.check cho vật chèn có xác suất "là vật chèn" > thr."""
    by = defaultdict(list)
    for r in rows:
        by[r["scene"]].append(r)
    for fid, rs in by.items():
        fr = ds["frames"][fid]
        scene = read_pts(ds, fr)
        parent = read_pts(ds, fr, "parent_bin") if fr.get("parent_bin") else scene
        g = ground(ds, fr, parent, [b for b in fr["boxes"] if not b.get("synthetic")], parent=bool(fr.get("parent_bin")))
        med = float(np.median(scene[:, 3]))
        for r in rs:
            b = fr["boxes"][r["idx"]]
            f = features(b, scene, g, [o for o in fr["boxes"] if o is not b], med)
            if f and prob(m, f) > thr:
                r["codes"] = (r["codes"] + " W9_unreal").strip()


def train(ds, out: Path) -> dict:
    rows = collect(ds)
    scenes = sorted({r["scene"] for r in rows})
    test = set(scenes[::3])   # một phần ba số cảnh gốc để thử, không cảnh nào vừa train vừa thử
    res = {"appearance": model(rows, APPEARANCE, test), "all": model(rows, ALL, test),
           "objects": {"synthetic": sum(r["synthetic"] for r in rows), "real": sum(1 - r["synthetic"] for r in rows)}}
    out.mkdir(parents=True, exist_ok=True)
    (out / "weights.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    md = [f"# Điểm trông như thật: {res['objects']['synthetic']} vật chèn, {res['objects']['real']} vật thật", ""]
    for k in ("appearance", "all"):
        m = res[k]
        md += [f"## {k}: AUC thử = {m['auc_test']} ({m['n_test']} vật thử, {m['n_train']} vật train)", "",
               "| Đặc trưng | Trọng số (dương = giống vật chèn) |", "|---|---|"]
        md += [f"| {n} | {w:+.2f} |" for w, n in sorted(zip(m["w"], m["features"]), key=lambda t: -abs(t[0]))] + [""]
    (out / "REPORT.md").write_text("\n".join(md), encoding="utf-8")
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["train", "score"])
    ap.add_argument("--ds", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--weights", type=Path, help="score: weights.json của train")
    a = ap.parse_args()
    ds = load_ds(a.ds)
    if a.cmd == "train":
        train(ds, a.out)
        print((a.out / "REPORT.md").read_text(encoding="utf-8"))
    else:
        m = json.loads(a.weights.read_text(encoding="utf-8"))["appearance"]
        rows = collect(ds)
        for r in rows:
            r["p_synthetic"] = round(prob(m, r), 3)
        with a.out.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        print(f"{a.out}: {len(rows)} vật")
