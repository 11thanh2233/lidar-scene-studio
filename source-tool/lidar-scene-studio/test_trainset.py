"""Xuất bộ train OpenPCDet từ một bộ giả rồi đọc lại theo cách loader của họ đọc: điểm và hộp còn khớp sau khi xoay trục."""
import math
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np

import trainset
from core import in_box, load_ds, read_pts
from test_collection import fake

BOX = ("x", "y", "z", "length", "width", "height", "yaw")


def read_back(root: Path, i: str):   # như CustomDataset.get_label / get_lidar của OpenPCDet
    rows = [line.strip().split(" ") for line in (root / "labels" / f"{i}.txt").read_text(encoding="utf-8").splitlines()]
    return np.load(root / "points" / f"{i}.npy"), np.array([r[:-1] for r in rows], np.float32)[:, :7], [r[-1] for r in rows]


def main():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        for forward, ahead in (("x", (10.0, 0.0)), (None, (0.0, 10.0)), ("-y", (0.0, -10.0))):
            src = root / str(forward)
            src.mkdir()
            ds = fake(src, scenes=5, length=2)
            ds.pop("forward")
            if forward:
                ds["forward"] = forward
            keys = list(ds["frames"])
            mark = dict(x=ahead[0], y=ahead[1], z=0.0, length=6.0, width=6.0, height=6.0, yaw=math.atan2(ahead[1], ahead[0]), label="xe  lạ")
            ds["frames"][keys[0]]["boxes"] = [mark]
            ds["frames"][keys[1]]["boxes"] = [dict(mark, z=50.0)]   # hộp không có điểm: frame thành trống, phải bỏ
            (src / "checks.csv").write_text(f"scene,codes\n{keys[2]},W5_sparse E1_overlap\n{keys[3]},W5_sparse\n")
            out = src / "out"
            r = trainset.export(ds, out, src / "checks.csv")
            assert (r["skipped_invalid"], r["skipped_empty"], r["train"] + r["val"]) == (1, 1, 8), r
            index = [line.split(",") for line in (out / "index.csv").read_text(encoding="utf-8").splitlines()[1:]]
            assert keys[2] not in [x[2] for x in index] and keys[3] in [x[2] for x in index]
            sets = {s: (out / "ImageSets" / f"{s}.txt").read_text().split() for s in ("train", "val")}
            assert sets["val"] and sorted(sets["train"] + sets["val"]) == [x[0] for x in index]
            assert not {x[3] for x in index if x[1] == "val"} & {x[3] for x in index if x[1] == "train"}   # không xé cảnh ra hai tập
            for i, _, fid, *_ in index:
                pts, boxes, names = read_back(out, i)
                orig, want = read_pts(ds, ds["frames"][fid]), ds["frames"][fid]["boxes"]
                assert pts.dtype == np.float32 and pts.shape == (len(orig), 4) and np.array_equal(pts[:, 3], orig[:, 3])
                got = [int(in_box(pts, dict(zip(BOX, map(float, b)))).sum()) for b in boxes]
                n = [k for k in (int(in_box(orig, b).sum()) for b in want) if k]
                assert len(got) == len(n) and all(abs(a - b) <= 2 for a, b in zip(got, n)), (got, n)
            _, b, names = read_back(out, index[0][0])
            assert np.allclose(b[0][:2], (10, 0), atol=1e-3) and abs(math.sin(b[0][6])) < 1e-3 and names == ["xe_lạ"]   # phía trước xe là +x
            assert "'car': 'Car'" in (out / "custom_dataset.yaml").read_text(encoding="utf-8")
            try:
                trainset.export(ds, out)
                raise AssertionError("phải từ chối ghi vào thư mục đã có file")
            except ValueError:
                pass
        kept = {k: dict(f, split="val" if f["group"] == "s1" else "train") for k, f in load_ds(root / "x" / "ds.json")["frames"].items()}
        assert trainset.split_of(kept, 0.5, 0) == {k: f["split"] for k, f in kept.items()}   # bộ đã chia sẵn thì giữ nguyên
        assert set(trainset.split_of({"a": {"group": "g"}, "b": {"group": "g"}}, 0.2, 0).values()) == {"train"}
    print("trainset ok")


if __name__ == "__main__":
    main()
