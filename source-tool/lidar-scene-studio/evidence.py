"""evidence.py — một lệnh, một trang HTML: tool làm được gì trên CHÍNH bộ dữ liệu của bạn, đo bằng số.

  python -I evidence.py --ds data/nusc.json --out out_evidence --targets 60 --jobs 4

Chạy lần lượt: chèn B0 (dán thẳng) và P1 (pilot) vào cùng các frame, chấm cả hai bằng validate.py; đo độ "trông như thật"
của vật chèn (realism.py); kiểm nhãn người gán (qc.py); áp mưa, sương, tuyết và đếm nhãn còn đủ điểm; liệt kê các ô
thiếu dữ liệu (rarity.py gaps); vẽ vài frame trước/sau. Mọi con số trên trang đều do lần chạy này tính ra, không chép sẵn.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # để chạy được với python3 -I

import argparse
import html
import json
import time
from collections import Counter

import numpy as np

import insert
import qc
import rarity
import realism
import tools
import validate
import weather
from core import MIN_PTS, in_box, load_ds, read_pts, rng_m

HERE = Path(__file__).resolve().parent
WX = [("Mưa 25 mm/h (đã hiệu chỉnh)", "rain", {"rate": 25}), ("Sương, tầm nhìn 50 m", "fog", {"v": 50}),
      ("Tuyết 5 mm/h (chưa hiệu chỉnh)", "snow", {"snow": 5})]


def survival(ds, ids, seed: int) -> list[tuple]:
    """Với từng điều kiện: tỉ lệ nhãn thật (≥ MIN_PTS điểm, trong 60 m) còn ≥ MIN_PTS điểm, chia gần/xa 30 m."""
    rng = np.random.default_rng(seed)
    out = []
    for name, model, kw in WX:
        kept = Counter()
        for fid in ids:
            fr = ds["frames"][fid]
            pts = read_pts(ds, fr)
            new, _ = weather.simulate(pts, fr["boxes"], model, rng, **kw)
            for b in fr["boxes"]:
                if rng_m(b) < 60 and in_box(pts, b).sum() >= MIN_PTS:
                    far = rng_m(b) >= 30
                    kept[far, "n"] += 1
                    kept[far, "ok"] += in_box(new, b).sum() >= MIN_PTS
        out.append((name, *(kept[f, "ok"] / max(kept[f, "n"], 1) for f in (False, True)), kept[False, "n"] + kept[True, "n"]))
    return out


def run(ds_path: Path, out: Path, targets: int, jobs: int, seed: int) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    ds = load_ds(ds_path)
    real = sorted(f for f, fr in ds["frames"].items() if fr.get("source", "real") == "real")
    ids = real[:: max(len(real) // targets, 1)][:targets]   # rải đều cả bộ thay vì N frame đầu (thường cùng một cảnh)
    t0 = time.perf_counter()
    bank = insert.build_bank(ds)
    arms = {}
    for mode in ("b0", "p1"):
        st = insert.run(ds, out / mode, mode, 3, seed, ids, bank=bank, jobs=jobs)
        sds = load_ds(out / mode / "dataset.json")
        rows, scenes = validate.check(sds)
        arms[mode] = {"stats": st, "sum": validate.summarize(rows, scenes), "ds": sds}
    rs = realism.train(arms["p1"]["ds"], out / "realism")
    sub = dict(ds, frames={f: ds["frames"][f] for f in ids})
    q = qc.run(sub)
    qc.write(q, out / "qc")
    surv = survival(ds, ids, seed)
    real_cells = rarity.tally(ds, False)
    gaps = rarity.gaps(real_cells, 20)[:10]
    rarity.write_specs(gaps, out / "specs", 10, "gaps")
    shots = []
    for fid in [f for f, fr in sorted(arms["p1"]["ds"]["frames"].items()) if any(b.get("synthetic") for b in fr["boxes"])][:3]:
        p = out / "img" / f"{len(shots)}.png"
        p.parent.mkdir(exist_ok=True)
        tools.render(arms["p1"]["ds"], fid, arms["p1"]["ds"]["frames"][fid], p)
        shots.append(p.relative_to(out).as_posix())
    page = out / "index.html"
    page.write_text(html_page(ds_path, len(ids), arms, rs, q, surv, gaps, real_cells, shots, time.perf_counter() - t0), encoding="utf-8")
    return page


def table(head, rows) -> str:
    th = "".join(f"<th>{html.escape(str(h))}</th>" for h in head)
    tr = "".join("<tr>" + "".join(f"<td>{html.escape(str(c))}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table>"


def html_page(ds_path, n, arms, rs, q, surv, gaps, real_cells, shots, secs) -> str:
    pct = lambda x: f"{100 * x:.0f}%"
    ins = [(m.upper(), a["sum"]["valid_extended_txt"], a["stats"]["inserted"], f"{a['stats']['scenes_per_hour_machine']:,}",
            ", ".join(f"{k} {v}" for k, v in a["sum"]["codes"].items() if k.startswith("E")) or "không có")
           for m, a in arms.items()]
    ap = rs["appearance"]
    tells = sorted(zip(ap["w"], ap["features"]), key=lambda t: -abs(t[0]))[:3]
    qcount = Counter(c for r in q for c in r["codes"].split())
    flagged = sum(bool(r["codes"]) for r in q)
    collapsed = Counter()
    for k, v in real_cells.items():
        collapsed[rarity.collapse(k)] += v
    css = (HERE / "ui" / "tokens.css").read_text(encoding="utf-8")
    return f"""<!doctype html><html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>LiDAR Scene Studio: kết quả trên {html.escape(Path(ds_path).name)}</title>
<style>{css}
body{{margin:0;background:var(--color-paper);color:var(--color-ink);font:var(--text-md)/1.55 var(--font-body)}}
main{{max-width:960px;margin:0 auto;padding:var(--space-xl) var(--space-lg)}}
h1{{font:var(--display-weight) var(--text-display)/1.2 var(--font-display);letter-spacing:var(--tracking-display);margin:0 0 var(--space-sm)}}
h2{{font:600 var(--text-section)/1.3 var(--font-display);margin:var(--space-2xl) 0 var(--space-sm)}}
p{{color:var(--color-ink-2);max-width:68ch}} .note{{color:var(--color-muted);font-size:var(--text-sm)}}
table{{border-collapse:collapse;width:100%;font-size:var(--text-sm);margin:var(--space-sm) 0}}
th,td{{text-align:left;padding:var(--space-2xs) var(--space-sm);border-bottom:var(--rule-hair) solid var(--color-rule)}}
th{{color:var(--color-muted);font-weight:500}} td{{font-variant-numeric:tabular-nums}}
img{{width:100%;border:var(--rule-hair) solid var(--color-rule);border-radius:var(--radius-card);margin:var(--space-xs) 0}}
</style><main>
<h1>Kết quả trên {html.escape(Path(ds_path).name)}</h1>
<p>{n} frame rải đều trong bộ dữ liệu, chạy trong {secs / 60:.0f} phút trên máy này. Mọi số dưới đây do lần chạy này tính ra.</p>

<h2>Chèn vật: dán thẳng (B0) so với pilot (P1)</h2>
<p>Mỗi frame chèn 3 vật lấy từ các cảnh khác. Scene hợp lệ = không vật chèn nào lơ lửng, chìm, đè vật khác, ra khỏi vùng lái được, xuyên vật cản hay mất hết điểm (E1–E5).</p>
{table(["Cách chèn", "Scene hợp lệ", "Vật chèn", "Scene/giờ máy", "Lỗi chặn"], ins)}
<p class="note">Checker do chính tool đặt luật; P1 được thiết kế để qua các luật đó. Bằng chứng độc lập hơn nằm ở mục tiếp theo và ở README (bẫy, detector).</p>

<h2>Vật chèn có trông như thật không</h2>
<p>Một bộ phân loại tuyến tính học phân biệt vật chèn với vật thật cùng lớp, cùng frame; thử trên các cảnh nó chưa thấy. AUC 0,5 là không phân biệt được.</p>
{table(["Bộ đặc trưng", "AUC trên cảnh thử", "Vật thử"], [("Chỉ hình dạng đám điểm", ap["auc_test"], ap["n_test"]), ("Thêm vị trí đặt", rs["all"]["auc_test"], rs["all"]["n_test"])])}
<p>Dấu vết mạnh nhất: {", ".join(f"{n} ({w:+.2f})" for w, n in tells)}. Trọng số dương nghĩa là giá trị cao trông giống vật chèn hơn.</p>

<h2>Kiểm nhãn người gán</h2>
<p>{flagged} trên {len(q)} hộp nhãn thật có cờ ({pct(flagged / max(len(q), 1))}). Phần lớn là mức báo nhầm nền, nên dùng làm danh sách để duyệt, không phải danh sách lỗi.</p>
{table(["Cờ", "Số hộp"], sorted(qcount.items()))}
<p class="note">Danh sách từng hộp: qc/qc.html.</p>

<h2>Thời tiết: nhãn còn đủ {MIN_PTS} điểm</h2>
{table(["Điều kiện", "Trong 30 m", "30–60 m", "Số nhãn"], [(a, pct(b), pct(c), d) for a, b, c, d in surv])}

<h2>Chỗ bộ dữ liệu còn thiếu</h2>
<p>Các ô lớp × khoảng cách × hướng × mức lộ có ít vật thật nhất. Mỗi ô đã được viết thành một bản mô tả cảnh trong specs/ để sinh thêm dữ liệu.</p>
{table(["Lớp", "Khoảng cách", "Hướng so với làn", "Mức lộ", "Vật thật"], [(*c[:4], collapsed[c]) for c in gaps])}

<h2>Vài frame sau khi chèn</h2>
{"".join(f'<img src="{s}" alt="Nhìn từ trên xuống và mặt cắt của các vật chèn, frame {i + 1}">' for i, s in enumerate(shots))}
</main></html>"""


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ds", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--targets", type=int, default=60, help="số frame (rải đều trong bộ dữ liệu)")
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()
    print(run(a.ds, a.out, a.targets, a.jobs, a.seed))
