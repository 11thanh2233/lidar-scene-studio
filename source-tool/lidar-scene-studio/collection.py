"""collection.py — một lệnh ra nguyên một bộ dữ liệu gồm nhiều loại tình huống hiếm, thay vì từng lô một tình huống.

  python -I collection.py --ds data/nusc_plus.json --recipe collections/viet-nam.json --scenes 200 --out out_vn

Công thức (collections/*.json) liệt kê các bản mô tả trong scenarios/ và tỉ trọng của từng tình huống. Lệnh này:
  1. lọc cảnh nền theo `location` (Việt Nam đi bên phải nên không lấy nền Singapore), rồi chia cảnh nền thành train/val;
  2. mỗi tập chỉ lấy vật nguồn trong cảnh nền của chính nó, nên không cảnh nào và không vật quét thật nào nằm ở cả hai tập;
  3. chạy từng tình huống qua scenespec.run (đủ luật đặt, che khuất, checker), bỏ cả cảnh nếu có frame dính mã E;
  4. gộp thành một dataset.json; ghi index.csv (mỗi frame một dòng) và dataset_card.md (được bao nhiêu so với xin).

Mặt đường, nhà cửa, xe nền vẫn là của bộ --ds. Muốn nền Việt Nam thật thì đưa scan Việt Nam vào --ds, công thức giữ nguyên.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # để chạy được với python3 -I

import argparse
import csv
import json
import shutil
from collections import Counter

import numpy as np

import insert
import rarity
import scenespec
from core import META_KEYS, load_ds, save_ds

HERE = Path(__file__).resolve().parent


def quotas(weights: list[float], total: int) -> list[int]:
    """Chia total cảnh theo tỉ trọng, tổng đúng bằng total (phần dư lớn nhất), tình huống nào cũng có ít nhất 1 cảnh."""
    if total < len(weights):
        raise ValueError(f"--scenes phải ít nhất bằng số tình huống ({len(weights)}).")
    raw = np.array(weights, float) / sum(weights) * (total - len(weights))
    out = np.floor(raw).astype(int)
    out[np.argsort(out - raw, kind="stable")[:total - len(weights) - out.sum()]] += 1
    return (out + 1).tolist()


def split_scenes(ds, recipe) -> tuple[dict, list[str]]:
    """{"train": ds con, "val": ds con} không chung cảnh nền, và ghi chú. Cần ≥ 2 cảnh mỗi tập vì vật nguồn không lấy từ chính cảnh đích."""
    real = {k: f for k, f in ds["frames"].items() if f.get("source", "real") == "real"}
    notes, want = [], [s.lower() for s in recipe.get("location", [])]
    if want and any(f.get("location") for f in real.values()):
        real = {k: f for k, f in real.items() if any(s in str(f.get("location", "")).lower() for s in want)}
        if not real:
            raise ValueError(f"Không cảnh nền nào ở {', '.join(want)}. Sửa trường location trong công thức.")
        notes.append(f"Chỉ lấy nền ở: {', '.join(want)}. {recipe.get('location_why', '')}".strip())
    elif want:
        notes.append("Bộ dữ liệu không ghi địa điểm nên không lọc được chiều lái của cảnh nền.")
    key = lambda k: k if real[k].get("group") is None else real[k]["group"]
    groups = sorted({key(k) for k in real}, key=str)
    n_val = max(2, round(recipe.get("val_share", 0.2) * len(groups))) if recipe.get("val_share", 0.2) else 0
    if n_val and len(groups) - n_val < 2:
        notes.append(f"Chỉ có {len(groups)} cảnh nền, không đủ để tách val: mọi frame thuộc train.")
        n_val = 0
    val = {groups[i] for i in np.random.default_rng(recipe.get("seed", 42)).permutation(len(groups))[:n_val]}
    part = lambda keep: dict(ds, _used=Counter(), frames={k: f for k, f in real.items() if keep(key(k))})
    out = {"train": part(lambda g: g not in val)}
    if val:
        out["val"] = part(lambda g: g in val)
    return out, notes


def run(recipe: dict, ds, out: Path, total: int, tick=lambda s: print(s, flush=True)) -> dict:
    if (out / "dataset.json").exists():
        raise ValueError(f"{out} đã có một bộ dữ liệu. Chọn thư mục khác.")
    sits = recipe["situations"]
    want = quotas([s.get("weight", 1) for s in sits], total)
    parts, notes = split_scenes(ds, recipe)
    n_val = quotas(want, max(len(want), round(total * recipe.get("val_share", 0.2)))) if "val" in parts else [0] * len(want)
    banks = {k: insert.build_bank(p) for k, p in parts.items()}
    (out / "points").mkdir(parents=True, exist_ok=True)
    frames, table = {}, []
    for i, (s, n) in enumerate(zip(sits, want)):
        spec = json.loads((HERE / "scenarios" / f"{s['spec']}.json").read_text(encoding="utf-8"))
        row = {"situation": s["spec"], "name": spec["name"], "want": n, "got": 0, "frames": 0, "invalid": 0, "why": Counter()}
        table.append(row)
        for part, k in (("val", min(n_val[i], n - 1)), ("train", n - min(n_val[i], n - 1))):
            if not k:
                continue
            sub = dict(spec, seed=recipe.get("seed", 42) + i, frames=dict(spec["frames"], scenes=k))   # seed riêng: mỗi tình huống bốc nền khác nhau
            errors = scenespec.validate_spec(sub, parts[part])
            if errors:   # bộ này không có lớp (trẻ em cần adapters.py --extra) hoặc không có pose: ghi lại, làm tiếp tình huống khác
                row["why"][errors[0].split(". Có:")[0]] += 1
                continue
            work = out / "_work"
            res = scenespec.run(sub, parts[part], work, banks[part])
            row["why"].update(res["report"]["rejects"])
            if res["clips"]:
                done = load_ds(res["dataset"])
                with (work / "checks.csv").open(encoding="utf-8") as f:
                    bad = {r["scene"] for r in csv.DictReader(f) if any(c.startswith("E") for c in r["codes"].split())}
                by = {f["parent"]: fid for fid, f in done["frames"].items()}
                for j, clip in enumerate(res["clips"]):
                    ids = [by[p] for p in clip]
                    if bad & set(ids) or not any(b.get("synthetic") for fid in ids for b in done["frames"][fid]["boxes"]):
                        row["invalid"] += 1
                        continue
                    row["got"] += 1
                    src = parts[part]["frames"][clip[0]]
                    parts[part]["_used"][src.get("seq", src.get("group"))] += 1
                    for fid in ids:
                        new = f"{s['spec']}__{fid}"
                        shutil.move(done["_root"] / done["frames"][fid]["bin"], out / "points" / f"{new}.bin")
                        frames[new] = dict(done["frames"][fid], bin=f"points/{new}.bin", situation=s["spec"], split=part, clip=f"{s['spec']}/{part}/{j}")
                        row["frames"] += 1
            shutil.rmtree(work, ignore_errors=True)
        tick(f"{row['name']}: {row['got']}/{row['want']} cảnh, {row['frames']} frame")
    if not frames:
        raise ValueError("Không tình huống nào đặt được: " + json.dumps({r["situation"]: dict(r["why"]) for r in table}, ensure_ascii=False))
    made = {"name": recipe["name"], "frames": frames, **{k: ds[k] for k in META_KEYS if k in ds}, "_root": ds["_root"]}
    save_ds(made, out / "dataset.json")
    made["_root"] = out.resolve()
    with (out / "index.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["frame", "split", "situation", "clip", "background_scene", "location", "inserted"])
        for fid, fr in frames.items():
            w.writerow([fid, fr["split"], fr["situation"], fr["clip"], fr.get("group"), fr.get("location", ""),
                        " ".join(b.get("mesh") or b["label"] for b in fr["boxes"] if b.get("synthetic"))])
    card(recipe, ds, made, table, notes, out / "dataset_card.md")
    return {"scenes": sum(r["got"] for r in table), "wanted": total, "frames": len(frames), "situations": sum(r["got"] > 0 for r in table),
            "split": dict(Counter(f["split"] for f in frames.values())), "dataset": str(out / "dataset.json")}


def card(recipe, ds, made, table, notes, path: Path):
    frames = made["frames"].values()
    things = {(f["clip"], b.get("track", (f["parent"], i)), b["label"], bool(b.get("mesh"))) for f in frames for i, b in enumerate(f["boxes"]) if b.get("synthetic")}
    cls, shaped = Counter(t[2] for t in things), Counter(t[2] for t in things if t[3])   # một vật đi qua nhiều frame tính một lần
    real, gen = rarity.tally(ds, False), rarity.tally(made, True)
    have = Counter()
    for k, v in real.items():
        have[k[0]] += v
    rare = rarity.summary(rarity.no_class(real), rarity.no_class(gen))
    wx = Counter(f.get("weather", {}).get("model", "trời quang") for f in frames)
    split = Counter(f["split"] for f in frames)
    bg = {s: {f.get("group") for f in frames if f["split"] == s} for s in split}
    lines = [f"# {recipe['name']}", "", f"{sum(r['got'] for r in table)} cảnh, {len(made['frames'])} frame, từ bộ nền `{ds.get('name', '?')}`. Mọi cảnh giữ lại đều qua checker (không mã E).", "",
             "| Tình huống | Xin | Được | Frame | Bỏ vì checker | Lý do hụt nhiều nhất |", "|---|---|---|---|---|---|"]
    lines += [f"| {r['name']} | {r['want']} | {r['got']} | {r['frames']} | {r['invalid']} | "
              + (", ".join(f"{k} {v}" for k, v in r["why"].most_common(2)).replace("|", "/") if r["got"] < r["want"] else "") + " |" for r in table]
    lines += ["", "## Chia tập", "", *[f"- {s}: {n} frame, {len(bg[s])} cảnh nền." for s, n in split.items()],
              "- Hai tập không chung cảnh nền và không chung vật quét thật. Mô hình 3D thì dùng chung ở cả hai tập: điểm val của các lớp này không đo được khả năng nhận hình dáng mới.", "",
              "## Vật chèn", "", "| Lớp | Số vật chèn | Trong đó từ mô hình 3D | Số nhãn thật trong bộ nền |", "|---|---|---|---|",
              *[f"| {k} | {v} | {shaped[k]} | {have[k.lower()]} |" for k, v in cls.most_common()], "",
              f"Bỏ cột lớp, {rare['gen_in_rare_pct']}% vật chèn nằm ở ô tình huống hiếm (dưới 0,1% số vật thật; `rarity.py`).",
              "Thời tiết: " + ", ".join(f"{k} {v} frame" for k, v in wx.items()) + ".", "", "## Giới hạn", "",
              "- **Chỉ tình huống là của Việt Nam. Mặt đường, nhà cửa và xe nền là của bộ nền**, chưa phải đường Việt Nam.",
              "- Mô hình 3D là hình học thô, kích thước ước theo vật thật; chưa đối chiếu với scan LiDAR thật của các vật đó.",
              "- Chưa đo bộ này có giúp detector trên đường Việt Nam hay không: việc đó cần tập thử thật có nhãn.",
              "- Ảnh camera (nếu bộ nền có) là ảnh gốc, không có vật chèn.", *[f"- {n}" for n in notes],
              *(["- Nguồn nuScenes: giấy phép CC BY-NC-SA 4.0 (phi thương mại, ghi công, chia sẻ tương tự)."] if "nusc" in str(ds.get("name", "")).lower() or "v1.0" in str(ds.get("name", "")) else []), ""]
    path.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ds", type=Path, required=True, help="dataset.json làm cảnh nền và kho vật nguồn")
    ap.add_argument("--recipe", type=Path, default=HERE / "collections" / "viet-nam.json")
    ap.add_argument("--scenes", type=int, default=200, help="tổng số cảnh xin, chia theo tỉ trọng trong công thức")
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        print(json.dumps(run(json.loads(a.recipe.read_text(encoding="utf-8")), load_ds(a.ds), a.out, a.scenes), ensure_ascii=False))
    except ValueError as e:
        sys.exit(str(e))
