"""Chạy trọn collection.py trên một bộ giả ghi ra đĩa: chia tập không rò rỉ, gộp đúng file, bỏ nền sai chiều lái."""
import csv
import json
import math
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np

import collection
import validate
from core import load_ds, read_pts
from test_selfcheck import scan

SIZE = {"car": (4.4, 1.8, 1.6), "motorcycle": (2.0, 0.7, 1.6), "pedestrian": (0.6, 0.6, 1.75)}


def fake(root: Path, scenes=10, length=5):
    r, frames = np.random.default_rng(3), {}
    for s in range(scenes):
        labels, boxes = ["car", "motorcycle", "pedestrian", "motorcycle", "car"], []
        for i, (d, a) in enumerate(zip((9, 11, 12, 15, 20), r.permutation(5) * 1.2 + r.uniform(0, 0.3))):
            l, w, h = SIZE[labels[i]]
            boxes.append(dict(x=d * math.cos(a), y=d * math.sin(a), z=-1.8 + h / 2, length=l, width=w, height=h, yaw=r.uniform(0, 6.28), label=labels[i], vis=4, inst=f"{s}_{i}"))
        for f in range(length):
            k = f"s{s}f{f}"
            scan(boxes, s * 20 + f).tofile(root / f"{k}.bin")
            frames[k] = {"bin": f"{k}.bin", "dim": 5, "group": f"s{s}", "source": "real", "ts": f * 0.5, "boxes": boxes,
                         "location": "singapore-onenorth" if s < 2 else "boston-seaport", "pose": {"R": np.eye(3).tolist(), "t": [0, 0, 0]}}
    (root / "ds.json").write_text(json.dumps({"name": "gia", "forward": "x", "frames": frames}))
    return load_ds(root / "ds.json")


def main():
    assert collection.quotas([3, 1, 1], 10) == [5, 3, 2] and sum(collection.quotas([1, 1, 1], 200)) == 200
    full = json.loads((collection.HERE / "collections" / "viet-nam.json").read_text(encoding="utf-8"))
    assert all((collection.HERE / "scenarios" / f"{s['spec']}.json").is_file() for s in full["situations"])
    pick = ("vn-xe-may-nguoc-chieu", "vn-mua-rao-xe-may", "vn-ba-gac-xich-lo", "vn-cho-chay-ngang", "tre-em-sau-xe-do")
    recipe = dict(full, situations=[{"spec": s, "weight": 1} for s in pick])
    with tempfile.TemporaryDirectory() as d:
        root, out = Path(d), Path(d) / "out"
        ds = fake(root)
        res = collection.run(recipe, ds, out, 15, tick=lambda s: None)
        made = load_ds(out / "dataset.json")
        F = made["frames"]
        assert res["situations"] == 4 and set(res["split"]) == {"train", "val"} and len(F) == res["frames"], res   # bộ giả không có pedestrian_child
        assert not (out / "_work").exists() and len(list((out / "points").iterdir())) == len(F)
        assert {f["location"] for f in F.values()} == {"boston-seaport"}   # nền đi bên trái bị bỏ
        bg = {s: {f["group"] for f in F.values() if f["split"] == s} for s in ("train", "val")}
        donors = {s: {ds["frames"][b["donor"].split("#")[0]]["group"] for f in F.values() if f["split"] == s for b in f["boxes"]
                      if b.get("synthetic") and not b.get("mesh")} for s in ("train", "val")}
        assert bg["train"] and bg["val"] and not (bg["train"] | donors["train"]) & (bg["val"] | donors["val"]), (bg, donors)
        assert len(bg["train"]) >= 5, bg   # rải trên các cảnh nền, không dồn vào vài cảnh đầu
        for f in F.values():   # file điểm và scan gốc đọc được từ chỗ mới, nhãn khớp điểm
            assert len(read_pts(made, f)) and len(read_pts(made, f, "parent_bin"))
        rows, _ = validate.check(made)
        assert rows and not [r for r in rows if any(c.startswith("E") for c in str(r["codes"]).split())]
        with (out / "index.csv").open(encoding="utf-8") as fh:
            assert {r["frame"] for r in csv.DictReader(fh)} == set(F)
        text = (out / "dataset_card.md").read_text(encoding="utf-8")
        assert "pedestrian_child" in text and "chưa phải đường Việt Nam" in text
        try:
            collection.run(recipe, ds, out, 15)
            raise AssertionError("phải từ chối ghi đè bộ đã có")
        except ValueError:
            pass
    print("collection ok")


if __name__ == "__main__":
    main()
