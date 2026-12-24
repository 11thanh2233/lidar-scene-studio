"""tools.py — các phần mềm phụ dựng trên đầu ra của insert.py / weather.py / validate.py.

  balance  phân bố lớp × khoảng cách trước và sau khi chèn (dataset đã đa dạng hơn chưa?)
  cvat     xuất scene tổng hợp thành task CVAT 3D có sẵn cuboid (duyệt, luyện annotator, bẫy QC)
  train    xuất thành bộ train detector theo định dạng OpenPCDet (trainset.py)
  review   trang HTML duyệt mù cho người: ảnh BEV + mặt cắt, bấm giờ, xuất CSV
  score    ghép CSV người duyệt với checker và đáp án bẫy -> scene hợp lệ / giờ công người
  report   bảng baseline -> pilot từ các summary.json
  offroad  tỉ lệ vật có tâm nằm ngoài vùng lái được của bản đồ (mốc: nhãn thật; so với B0, P1)

  python tools.py balance --real data/vf.json --syn out/p1/dataset.json --out out/balance
  python tools.py cvat    --ds out/p1/dataset.json --out out/cvat_p1
  python tools.py train   --ds out/p1/dataset.json --checks out/p1/checks.csv --out out/train_p1
  python tools.py review  --ds out/traps/dataset.json --out out/review
  python tools.py score   --csv review.csv --checks out/traps/checks.csv --answer out/traps/MANIFEST.csv
  python tools.py report  --runs b0=out/b0 p1=out/p1 --out out/REPORT.md
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # để chạy được với python3 -I

import argparse
import csv
import html
import io
import json
import math
import zipfile
from collections import Counter
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from core import Ground, corners, in_box, load_ds, rate, read_pts, rng_m, to_local, wilson
from cvatio import CAM_ORDER, CVAT_ORIGIN, cvat, pcd_bytes, project_boxes  # noqa: F401 (app.py và CLI dùng qua tools)

# Bảng màu chuẩn của skill dataviz (đã chạy validate_palette.js: mọi kiểm tra PASS, các màu nhạt cần nhãn trực tiếp).
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4"]
INK, INK2, GRID, SURFACE = "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb"
BINS = (0, 10, 20, 30, 40, 60)


def _style(ax):
    ax.set_facecolor(SURFACE)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(GRID)
    ax.tick_params(colors=INK2, length=0, labelsize=9)
    ax.grid(color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


# ---------------------------------------------------------------- balance
def balance(real, syn, out: Path):
    """Đếm nhãn theo lớp và theo bin khoảng cách: thật so với thật + tổng hợp."""
    out.mkdir(parents=True, exist_ok=True)
    count = lambda ds, pick: Counter((b["label"], int(np.searchsorted(BINS, min(rng_m(b), 59.9), "right")) - 1)
                                     for f in ds["frames"].values() for b in f["boxes"] if pick(b))
    r = count(real, lambda b: True)
    s = count(syn, lambda b: b.get("synthetic"))
    classes = sorted({c for c, _ in r | s}, key=lambda c: -sum(v for (k, _), v in r.items() if k == c))
    rows = []
    for c in classes:
        rc, sc = sum(v for (k, _), v in r.items() if k == c), sum(v for (k, _), v in s.items() if k == c)
        rows.append({"class": c, "real": rc, "inserted": sc, "after": rc + sc,
                     **{f"{BINS[i]}-{BINS[i + 1]}m": f"{r[(c, i)]}+{s[(c, i)]}" for i in range(len(BINS) - 1)}})
    with (out / "balance.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    imb = lambda key: max(x[key] for x in rows) / max(min(x[key] for x in rows), 1)
    fig, ax = plt.subplots(figsize=(7, 0.6 * len(rows) + 1.6), facecolor=SURFACE)
    _style(ax)
    y = np.arange(len(rows))
    for off, key, col, name in ((-0.2, "real", SERIES[0], "Thật"), (0.2, "after", SERIES[1], "Thật + chèn")):
        vals = [x[key] for x in rows]
        ax.barh(y + off, vals, 0.36, color=col, label=name)
        for yy, v in zip(y + off, vals):
            ax.text(v, yy, f" {v}", va="center", color=INK, fontsize=9)
    ax.set_yticks(y, [x["class"] for x in rows], color=INK)
    ax.invert_yaxis()
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("Số nhãn", color=INK2)
    ax.set_title(f"Lệch lớp (lớn nhất ÷ nhỏ nhất): {imb('real'):.0f}× → {imb('after'):.0f}×", color=INK, loc="left", fontsize=11)
    ax.legend(frameon=False, labelcolor=INK2, loc="lower right")
    fig.tight_layout()
    fig.savefig(out / "balance.png", dpi=150)
    plt.close(fig)
    return rows, imb("real"), imb("after")


def survival_chart(csv_path: Path, out_png: Path, pick=("naive_0.5", "fog_100", "fog_50", "rain_25", "rain_25_goodin")):
    """Đường "nhãn còn ≥ 5 điểm" theo khoảng cách cho vài điều kiện thời tiết (đọc label_survival.csv)."""
    rows = {r["condition"]: r for r in csv.DictReader(csv_path.open())}
    cols = [c for c in next(iter(rows.values())) if c.endswith("m")]
    fig, ax = plt.subplots(figsize=(7.5, 4), facecolor=SURFACE)
    _style(ax)
    ends = []
    for name, col in zip([p for p in pick if p in rows], SERIES):
        ys = [100 * float(rows[name][c]) for c in cols]
        ax.plot(cols, ys, color=col, linewidth=2, marker="o", markersize=8, markeredgecolor=SURFACE, markeredgewidth=2, label=name)
        ends.append((ys[-1], name))
    for yv in sorted({round(y) for y, _ in ends}):  # nhãn trực tiếp ở cuối đường; các đường trùng điểm cuối gộp một nhãn
        ax.text(len(cols) - 0.85, yv, ", ".join(n for y, n in ends if round(y) == yv), color=INK, fontsize=9, va="center")
    ax.set_xlim(-0.2, len(cols) + 1.4)
    ax.set_ylim(-3, 105)
    ax.set_ylabel("% nhãn còn ≥ 5 điểm", color=INK2)
    ax.set_xlabel("Khoảng cách tới cảm biến", color=INK2)
    ax.set_title("Thời tiết xoá nhãn ở xa, bỏ điểm đều thì không", color=INK, loc="left", fontsize=11)
    ax.legend(frameon=False, labelcolor=INK2, loc="lower left", fontsize=9)
    fig.tight_layout()
    fig.savefig(out_png, dpi=150)
    plt.close(fig)


# ---------------------------------------------------------------- CVAT 3D
# ---------------------------------------------------------------- ảnh duyệt
def _rect(ax, b, color, lw=1.5, z=2):
    c = corners(b)
    ax.plot(*np.vstack([c, c[:1]]).T, color=color, linewidth=lw, zorder=z)
    head = np.array([[b["x"], b["y"]], [b["x"] + math.cos(b["yaw"]) * b["length"] / 2, b["y"] + math.sin(b["yaw"]) * b["length"] / 2]])
    ax.plot(*head.T, color=color, linewidth=lw, zorder=z)


def render(ds, fid, fr, path: Path):
    """Một ảnh cho mỗi scene: BEV toàn cảnh + với từng vật chèn một BEV cận cảnh và một mặt cắt dọc thân vật."""
    pts = read_pts(ds, fr)
    syn = [b for b in fr["boxes"] if b.get("synthetic")][:3]
    g = Ground(pts, fr["boxes"])
    fig = plt.figure(figsize=(13, 7.2), facecolor=SURFACE)
    gs = fig.add_gridspec(3, 4, width_ratios=[1, 1, 0.8, 1.1])
    ax = fig.add_subplot(gs[:, :2])
    near = np.abs(pts[:, :2]).max(1) < 50
    ax.scatter(pts[near, 0], pts[near, 1], s=0.15, c="#6f6e69", linewidths=0)
    for b in fr["boxes"]:
        if not b.get("synthetic"):
            _rect(ax, b, INK2, 1)
    for n, b in enumerate(syn):
        _rect(ax, b, SERIES[n], 2)
        ax.annotate(str(n + 1), (b["x"], b["y"]), xytext=(6, 6), textcoords="offset points", color=INK, fontsize=12, weight="bold")
    ax.plot(0, 0, marker="^", color=INK, markersize=8)
    ax.set_xlim(-50, 50)
    ax.set_ylim(-50, 50)
    ax.set_aspect("equal")
    ax.set_title("Nhìn từ trên xuống (m). Tam giác = xe thu dữ liệu, khung xám = nhãn thật, khung màu = vật cần duyệt",
                 color=INK, fontsize=9, loc="left")
    ax.tick_params(colors=INK2, labelsize=8)
    ax.set_facecolor(SURFACE)
    for n, b in enumerate(syn):
        z = fig.add_subplot(gs[n, 2])
        m = np.hypot(pts[:, 0] - b["x"], pts[:, 1] - b["y"]) < 9
        own = in_box(pts, b)
        z.scatter(pts[m & ~own, 0], pts[m & ~own, 1], s=1.2, c="#6f6e69", linewidths=0)
        z.scatter(pts[own, 0], pts[own, 1], s=3, c=SERIES[n], linewidths=0)
        for o in fr["boxes"]:
            if o is not b and math.hypot(o["x"] - b["x"], o["y"] - b["y"]) < 12:
                _rect(z, o, INK2, 1, z=3)  # nổi trên hộp đang duyệt: vật nhỏ bị hộp chèn đè lên vẫn thấy
        _rect(z, b, SERIES[n], 1.5)
        z.set_xlim(b["x"] - 8, b["x"] + 8)
        z.set_ylim(b["y"] - 8, b["y"] + 8)
        z.set_aspect("equal")
        z.set_title(f"Vật {n + 1}: {b['label']}, cách {rng_m(b):.0f} m", color=INK, fontsize=9, loc="left")
        z.tick_params(colors=INK2, labelsize=7)
        z.set_facecolor(SURFACE)
        s = fig.add_subplot(gs[n, 3])  # mặt cắt: trục ngang = dọc thân vật, trục đứng = z
        loc = to_local(pts[:, :2], b)
        band = (np.abs(loc[:, 1]) < b["width"] / 2 + 0.5) & (np.abs(loc[:, 0]) < b["length"] / 2 + 4)
        s.scatter(loc[band & ~own, 0], pts[band & ~own, 2], s=2, c="#6f6e69", linewidths=0)
        s.scatter(loc[own, 0], pts[own, 2], s=4, c=SERIES[n], linewidths=0)
        hl, zb = b["length"] / 2, b["z"] - b["height"] / 2
        s.plot([-hl, hl, hl, -hl, -hl], [zb, zb, zb + b["height"], zb + b["height"], zb], color=SERIES[n], linewidth=1.5)
        gz = g.z(b["x"], b["y"])
        s.axhline(gz, color=INK2, linewidth=1, linestyle="--")
        s.set_xlim(-hl - 4, hl + 4)
        s.set_ylim(gz - 1, gz + max(3.5, b["height"] + 1))
        s.set_aspect("equal")
        s.set_title("Mặt cắt dọc thân vật (nét đứt = mặt đường ước lượng)", color=INK, fontsize=8, loc="left")
        s.tick_params(colors=INK2, labelsize=7)
        s.set_facecolor(SURFACE)
    fig.tight_layout()
    fig.savefig(path, dpi=80)
    plt.close(fig)


REASONS = [("chong", "Chồng / đè lên vật khác"), ("ngoai_duong", "Không nằm trên mặt đường"),
           ("lo_lung", "Lơ lửng hoặc chìm"), ("xuyen", "Xuyên tường, cây, xe khác"),
           ("khong_diem", "Hộp không có điểm"), ("khac", "Lý do khác")]

PAGE = """<!doctype html>
<html lang="vi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>Duyệt scene hợp lệ</title>
<style>
:root {
  --bg: #fcfcfb; --fg: #0b0b0b; --muted: #52514e; --line: #c9c8c2; --accent: #1f5fb0;
  @media (prefers-color-scheme: dark) { --bg: #1a1a19; --fg: #f0efec; --muted: #c3c2b7; --line: #55544f; --accent: #8ab8f5; }
  color-scheme: light dark;
  accent-color: var(--accent);
}
body { margin: 0; padding: 1rem; background: var(--bg); color: var(--fg); font: 1rem/1.5 system-ui, sans-serif; }
main { max-inline-size: 72rem; margin-inline: auto; }
h1 { font-size: 1.25rem; margin-block: 0 .25rem; }
h2 { font-size: 1.05rem; margin-block: 1rem .5rem; }
h2:focus { outline: none; }
p { margin-block: .25rem; color: var(--muted); }
progress { inline-size: 100%; block-size: .6rem; }
/* ảnh render luôn nền sáng: giữ khung sáng cho ảnh ở cả hai chế độ */
img { display: block; max-inline-size: 100%; block-size: auto; background: #fcfcfb; border: 1px solid var(--line); }
fieldset { border: 1px solid var(--line); border-radius: .5rem; margin: 1rem 0 0; padding: .5rem 1rem; }
legend { font-weight: 600; padding-inline: .25rem; }
.opts { display: flex; flex-wrap: wrap; gap: .25rem 1.5rem; }
.opt { display: flex; align-items: center; gap: .5rem; min-block-size: 48px; }
.opt input { inline-size: 1.25rem; block-size: 1.25rem; margin: 0; }
kbd { border: 1px solid var(--line); border-radius: .25rem; padding: 0 .3rem; font: inherit; font-size: .85em; }
textarea, button, input[type=text], input:not([type]) { font: inherit; font-size: max(1rem, 1em); }
input:not([type]) { min-block-size: 48px; box-sizing: border-box; padding: .5rem; inline-size: min(24rem, 100%); }
textarea { inline-size: 100%; box-sizing: border-box; padding: .5rem; margin-block-start: .25rem; }
.row { display: flex; flex-wrap: wrap; gap: .75rem; margin-block: 1rem; }
button { min-block-size: 48px; padding: 0 1.25rem; border: 1px solid var(--line); border-radius: .5rem; background: transparent; color: inherit; cursor: pointer; }
button[type=submit] { background: var(--accent); border-color: var(--accent); color: var(--bg); font-weight: 600; }
:focus-visible { outline: 3px solid var(--accent); outline-offset: 2px; }
</style>
</head>
<body>
<main>
<h1>Duyệt scene hợp lệ</h1>
<p>Xem các vật được đánh số trong ảnh. Scene hợp lệ khi <strong>mọi</strong> vật đánh số: không chồng vật khác, nằm trên mặt đường, đáy chạm mặt đường, không xuyên qua vật cản, và có điểm trong hộp. Thời gian mỗi scene được ghi lại.</p>
<progress id="bar" value="0" max="1" aria-label="Tiến độ duyệt"></progress>
<p id="status" role="status"></p>
<form id="start" aria-labelledby="start-title" hidden>
  <h2 id="start-title">Bắt đầu</h2>
  <label for="reviewer">Tên hoặc mã người duyệt</label><br>
  <input id="reviewer" name="reviewer" required autocomplete="off" autocapitalize="none" spellcheck="false">
  <div class="row"><button type="submit">Bắt đầu duyệt</button></div>
</form>
<form id="form" aria-labelledby="title" hidden>
  <h2 id="title" tabindex="-1"></h2>
  <img id="img" alt="" width="1040" height="576">
  <fieldset>
    <legend>Kết luận (bắt buộc)</legend>
    <div class="opts">
      <div class="opt"><input type="radio" name="verdict" id="v1" value="hop_le" required><label for="v1">Hợp lệ <kbd>1</kbd></label></div>
      <div class="opt"><input type="radio" name="verdict" id="v2" value="khong_hop_le"><label for="v2">Không hợp lệ <kbd>2</kbd></label></div>
      <div class="opt"><input type="radio" name="verdict" id="v3" value="khong_chac"><label for="v3">Không chắc <kbd>3</kbd></label></div>
    </div>
  </fieldset>
  <fieldset>
    <legend>Nếu không hợp lệ: vì sao?</legend>
    <div class="opts">__REASONS__</div>
  </fieldset>
  <label for="note">Ghi chú (không bắt buộc)</label>
  <textarea id="note" name="note" rows="2"></textarea>
  <div class="row">
    <button type="submit">Lưu và sang scene tiếp</button>
    <button type="button" id="back">Quay lại scene trước</button>
    <button type="button" id="csv">Tải kết quả CSV</button>
  </div>
</form>
</main>
<script>
const SCENES = __SCENES__;
const KEY = "lss-review:" + SCENES.join("|").length + ":" + SCENES[0];
const $ = (id) => document.getElementById(id);
const form = $("form");
let state = { reviewer: "", i: 0, rows: {} };
try { state = JSON.parse(localStorage.getItem(KEY)) || state; } catch { /* trình duyệt chặn storage: vẫn duyệt được */ }
const save = () => { try { localStorage.setItem(KEY, JSON.stringify(state)); } catch { /* bỏ qua */ } };
let shownAt = 0;

function show() {
  const done = Object.keys(state.rows).length;
  $("bar").value = done / SCENES.length;
  if (state.i >= SCENES.length) {
    form.hidden = true;
    $("status").textContent = "Đã duyệt xong " + done + "/" + SCENES.length + " scene. Tệp CSV đã sẵn sàng.";
    downloadCsv();
    return;
  }
  const id = SCENES[state.i];
  form.hidden = false;
  form.reset();
  const old = state.rows[id];
  if (old) {
    form.elements.verdict.value = old.verdict;
    old.reasons.split(" ").filter(Boolean).forEach((r) => { form.elements["r_" + r].checked = true; });
    form.elements.note.value = old.note;
  }
  $("title").textContent = "Scene " + (state.i + 1) + "/" + SCENES.length;
  $("img").src = "img/" + id + ".png";
  $("img").alt = "Ảnh point cloud của scene " + (state.i + 1) + ": nhìn từ trên xuống và mặt cắt từng vật cần duyệt";
  $("status").textContent = "Đã duyệt " + done + "/" + SCENES.length + ".";
  $("title").focus();
  shownAt = performance.now();
}

form.addEventListener("submit", (e) => {
  e.preventDefault();
  const id = SCENES[state.i];
  const reasons = [...form.querySelectorAll("input[type=checkbox]:checked")].map((c) => c.value).join(" ");
  const prev = state.rows[id] ? state.rows[id].seconds : 0;
  state.rows[id] = { verdict: form.elements.verdict.value, reasons, note: form.elements.note.value,
                     seconds: Math.round((prev + (performance.now() - shownAt) / 1000) * 10) / 10 };
  state.i += 1;
  save();
  show();
});
$("back").addEventListener("click", () => { if (state.i > 0) { state.i -= 1; save(); show(); } });
$("csv").addEventListener("click", downloadCsv);
document.addEventListener("keydown", (e) => {
  if (form.hidden || e.target.matches("textarea") || e.metaKey || e.ctrlKey || e.altKey) return;
  const radio = { 1: "v1", 2: "v2", 3: "v3" }[e.key];
  if (radio) { $(radio).checked = true; $(radio).focus(); }
});

function downloadCsv() {
  const q = (s) => '"' + String(s).replaceAll('"', '""') + '"';
  const lines = ["reviewer,scene,verdict,reasons,seconds,note"];
  for (const [id, r] of Object.entries(state.rows)) lines.push([state.reviewer, id, r.verdict, r.reasons, r.seconds, r.note].map(q).join(","));
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob(["\\ufeff" + lines.join("\\n")], { type: "text/csv" }));
  a.download = "review_" + (state.reviewer || "nguoi-duyet") + ".csv";
  a.click();
  URL.revokeObjectURL(a.href);
}

$("start").addEventListener("submit", (e) => {
  e.preventDefault();
  state.reviewer = $("reviewer").value.trim();
  save();
  $("start").hidden = true;
  show();
});
if (state.reviewer) show(); else { $("start").hidden = false; }
</script>
</body>
</html>
"""


def review(ds, out: Path, seed: int = 42, limit: int | None = None):
    """Sinh trang duyệt mù: không hiện mã lỗi của checker, không hiện scene nào là bẫy, thứ tự xáo theo seed."""
    (out / "img").mkdir(parents=True, exist_ok=True)
    ids = sorted(ds["frames"])
    np.random.default_rng(seed).shuffle(ids)
    ids = ids[:limit]
    for fid in ids:
        render(ds, fid, ds["frames"][fid], out / "img" / f"{fid}.png")
    opts = "".join(f'<div class="opt"><input type="checkbox" name="r_{k}" id="r_{k}" value="{k}">'
                   f'<label for="r_{k}">{html.escape(v)}</label></div>' for k, v in REASONS)
    (out / "index.html").write_text(PAGE.replace("__REASONS__", opts).replace("__SCENES__", json.dumps(ids)), encoding="utf-8")
    return len(ids)


def score(review_csv: Path, checks_csv: Path, answer_csv: Path | None, reviewer: str | None = None):
    """Số liệu người duyệt: tỉ lệ hợp lệ do người xác nhận, giờ công, đồng thuận với checker, tỉ lệ bắt bẫy."""
    rows = [r for r in csv.DictReader(review_csv.open(encoding="utf-8-sig")) if not reviewer or r["reviewer"] == reviewer]
    bad = {r["scene"] for r in csv.DictReader(checks_csv.open()) if any(c.startswith("E") for c in r["codes"].split())}
    traps = {r["scene"] for r in csv.DictReader(answer_csv.open())} if answer_csv else set()
    n = len(rows)
    ok = sum(r["verdict"] == "hop_le" for r in rows)
    hours = sum(float(r["seconds"]) for r in rows) / 3600
    agree = sum((r["verdict"] == "hop_le") == (r["scene"] not in bad) for r in rows if r["verdict"] != "khong_chac")
    sure = sum(r["verdict"] != "khong_chac" for r in rows)
    caught = sum(r["verdict"] == "khong_hop_le" for r in rows if r["scene"] in traps)
    out = {"scenes_reviewed": n, "human_valid": rate(ok, n), "human_hours": round(hours, 3),
           "valid_scenes_per_human_hour": round(ok / hours, 1) if hours else None,
           "median_seconds_per_scene": float(np.median([float(r["seconds"]) for r in rows])) if rows else None,
           "agree_with_checker": rate(agree, sure)}
    if traps:
        out["traps_caught_by_human"] = rate(caught, sum(r["scene"] in traps for r in rows))
    return out


def offroad(ds, synthetic_only: bool) -> dict:
    """Tỉ lệ vật có TÂM nằm ngoài vùng lái được của bản đồ (người đi bộ: tính cả vỉa hè, vạch qua đường).

    Phép đo này không dùng lưới, không dùng ngưỡng nào của checker: chạy trên nhãn thật để có mốc so sánh,
    rồi trên B0 và P1. Cần dataset có bản đồ (map_root + pose).
    """
    import maps
    from core import VEHICLES
    k = Counter()
    for fr in ds["frames"].values():
        bs = [b for b in fr["boxes"] if b.get("synthetic") or not synthetic_only]
        if not bs:
            continue
        xy = np.array([[b["x"], b["y"]] for b in bs])
        road = maps.contains(ds["map_root"], fr["location"], fr["pose"], xy, False)
        walk = maps.contains(ds["map_root"], fr["location"], fr["pose"], xy, True)
        for b, r, w in zip(bs, road, walk):
            grp = "pedestrian" if b["label"] == "pedestrian" else ("vehicle" if b["label"] in VEHICLES else "barrier_cone")
            for g in (grp, "all"):
                k[g, "n"] += 1
                k[g, "off"] += not (w if grp == "pedestrian" else r)
    return {g: rate(k[g, "off"], k[g, "n"]) for g in ("vehicle", "pedestrian", "barrier_cone", "all")}


def report(runs: dict[str, Path], out: Path):
    """Bảng baseline -> pilot. Mỗi run là thư mục có dataset.json (stats của insert.py) và summary.json (validate.py)."""
    lines = ["| Nhánh | Scene hợp lệ (E1–E3, theo câu chữ đề) | Scene hợp lệ (E1–E5, số chính) | Vật chèn | Scene/giờ máy | Scene hợp lệ/giờ máy | Mã lỗi |",
             "|---|---|---|---|---|---|---|"]
    for name, d in runs.items():
        st = json.loads((d / "dataset.json").read_text()).get("stats", {})
        sm = json.loads((d / "summary.json").read_text())
        sph = st.get("scenes_per_hour_machine", 0)
        codes = ", ".join(f"{k} {v}" for k, v in sm["codes"].items()) or "không có"
        lines.append(f"| {name} | {sm['valid_official_txt']} | {sm['valid_extended_txt']} | {sm['objects']} | {sph:,} | "
                     f"{round(sph * sm['valid_extended'] / max(sm['scenes'], 1)):,} | {codes} |")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return "\n".join(lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["balance", "cvat", "train", "review", "score", "report", "survival", "offroad"])
    ap.add_argument("--synthetic-only", action="store_true", help="offroad: chỉ tính vật chèn")
    ap.add_argument("--bake", action="store_true", help="cvat: vẽ sẵn hình chiếu cuboid lên ảnh camera (cho CVAT trước 2.84)")
    ap.add_argument("--ds", type=Path)
    ap.add_argument("--real", type=Path)
    ap.add_argument("--syn", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--csv", type=Path)
    ap.add_argument("--checks", type=Path)
    ap.add_argument("--answer", type=Path)
    ap.add_argument("--runs", nargs="+", help="tên=thư_mục")
    ap.add_argument("--limit", type=int, help="cvat/review: chỉ lấy N scene")
    a = ap.parse_args()
    if a.cmd == "balance":
        rows, before, after = balance(load_ds(a.real), load_ds(a.syn), a.out)
        print((a.out / "balance.csv").read_text() + f"lệch lớp {before:.0f}× -> {after:.0f}×")
    elif a.cmd == "cvat":
        print("%d frame, %d cuboid -> %s" % (*cvat(load_ds(a.ds), a.out, a.limit, bake=a.bake), a.out))
    elif a.cmd == "train":
        import trainset
        print(json.dumps(trainset.export(load_ds(a.ds), a.out, a.checks), ensure_ascii=False))
    elif a.cmd == "review":
        print(f"{review(load_ds(a.ds), a.out, limit=a.limit)} scene -> {a.out / 'index.html'}")
    elif a.cmd == "score":
        print(json.dumps(score(a.csv, a.checks, a.answer), ensure_ascii=False, indent=1))
    elif a.cmd == "offroad":
        print(json.dumps(offroad(load_ds(a.ds), a.synthetic_only), ensure_ascii=False, indent=1))
    elif a.cmd == "survival":
        survival_chart(a.csv, a.out)
        print(a.out)
    else:
        print(report({r.split("=")[0]: Path(r.split("=")[1]) for r in a.runs}, a.out))
