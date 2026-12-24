"""trainset.py — xuất một dataset.json thành bộ train theo định dạng "custom dataset" của OpenPCDet.

  python tools.py train --ds out_vn/dataset.json --out out_vn_train
  python tools.py train --ds out/p1/dataset.json --checks out/p1/checks.csv --out out_train   # bỏ frame dính mã E

Ra: points/000000.npy (x y z intensity, float32), labels/000000.txt (x y z dx dy dz heading lớp), ImageSets/{train,val}.txt,
custom_dataset.yaml (cấu hình đã điền lớp), index.csv (số thứ tự -> frame gốc), HUONG_DAN.md.
Trục x là hướng xe tiến, như quy ước của OpenPCDet; bộ có hướng tiến khác (nuScenes: y) được xoay cả điểm lẫn hộp.
"""
from __future__ import annotations

import csv
import re
import shutil
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from core import in_box, read_pts
from insert import rotate
from scenespec import forward_yaw

# Phần chấm của OpenPCDet theo KITTI chỉ biết 6 tên này; lớp không có tương ứng dồn vào Van.
KITTI = {"car": "Car", "pedestrian": "Pedestrian", "pedestrian_child": "Pedestrian", "bicycle": "Cyclist", "motorcycle": "Cyclist",
         "truck": "Truck", "bus": "Truck", "trailer": "Truck", "construction_vehicle": "Truck"}

YAML = """DATASET: 'CustomDataset'
DATA_PATH: '../data/custom'

# x, y: 1024 ô (bội của 16); z: 40 ô, đúng yêu cầu của detector dùng voxel
POINT_CLOUD_RANGE: [-51.2, -51.2, -5.0, 51.2, 51.2, 3.0]

MAP_CLASS_TO_KITTI: {
%s
}

DATA_SPLIT: {
    'train': train,
    'test': val
}

INFO_PATH: {
    'train': [custom_infos_train.pkl],
    'test': [custom_infos_val.pkl],
}

POINT_FEATURE_ENCODING: {
    encoding_type: absolute_coordinates_encoding,
    used_feature_list: ['x', 'y', 'z', 'intensity'],
    src_feature_list: ['x', 'y', 'z', 'intensity'],
}

# Không bật gt_sampling: dữ liệu đã chèn vật sẵn, dán thêm vật vào chỗ bất kỳ sẽ phá các cảnh này.
DATA_AUGMENTOR:
    DISABLE_AUG_LIST: ['placeholder']
    AUG_CONFIG_LIST:
        - NAME: random_world_flip
          ALONG_AXIS_LIST: ['x', 'y']
        - NAME: random_world_rotation
          WORLD_ROT_ANGLE: [-0.78539816, 0.78539816]
        - NAME: random_world_scaling
          WORLD_SCALE_RANGE: [0.95, 1.05]

DATA_PROCESSOR:
    - NAME: mask_points_and_boxes_outside_range
      REMOVE_OUTSIDE_BOXES: True
    - NAME: shuffle_points
      SHUFFLE_ENABLED: {
        'train': True,
        'test': False
      }
    - NAME: transform_points_to_voxels
      VOXEL_SIZE: [0.1, 0.1, 0.2]
      MAX_POINTS_PER_VOXEL: 5
      MAX_NUMBER_OF_VOXELS: {
        'train': 150000,
        'test': 150000
      }
"""


def split_of(frames: dict, val_share: float, seed: int) -> dict:
    """id frame -> "train"/"val". Frame đã ghi split (collection.py) thì giữ; không thì chia theo cảnh, không xé một cảnh ra hai tập."""
    if all(f.get("split") in ("train", "val") for f in frames.values()):
        return {k: f["split"] for k, f in frames.items()}
    key = {k: k if f.get("group") is None else str(f["group"]) for k, f in frames.items()}
    groups = sorted(set(key.values()))
    n = min(max(1, round(val_share * len(groups))), len(groups) - 1)
    val = {groups[i] for i in np.random.default_rng(seed).permutation(len(groups))[:n]}
    return {k: "val" if g in val else "train" for k, g in key.items()}


def export(ds, out: Path, checks: Path | None = None, val_share: float = 0.2, seed: int = 42) -> dict:
    out = Path(out)
    if out.exists() and any(out.iterdir()):
        raise ValueError(f"{out} đã có file. Chọn thư mục trống.")
    bad = set()
    if checks:
        with Path(checks).open(encoding="utf-8-sig") as f:
            bad = {r["scene"] for r in csv.DictReader(f) if any(c.startswith("E") for c in r["codes"].split())}
    use = {k: f for k, f in ds["frames"].items() if k not in bad}
    split, turn = split_of(use, val_share, seed) if use else {}, -forward_yaw(ds)
    for d in ("points", "labels", "ImageSets"):
        (out / d).mkdir(parents=True, exist_ok=True)
    ids, rows, count, sizes, empty = {"train": [], "val": []}, [], Counter(), defaultdict(list), 0
    for fid, fr in use.items():
        pts = read_pts(ds, fr)
        pts = pts[np.isfinite(pts[:, :3]).all(1)]
        lines = []
        for b in fr["boxes"]:
            if not in_box(pts, b).any():   # nhãn không có điểm nào: detector không thể học
                continue
            # shortcut: định dạng này chỉ có góc quay quanh trục đứng, bỏ pitch/roll của hộp; cần thì đổi sang định dạng khác
            _, q = rotate(np.zeros((0, 3)), b, turn)
            name = re.sub(r"\s+", "_", b["label"].strip())
            lines.append(" ".join(f"{q[a]:.4f}" for a in ("x", "y", "z", "length", "width", "height", "yaw")) + f" {name}")
            count[split[fid], name] += 1
            sizes[name].append((q["length"], q["width"], q["height"]))
        if not lines:   # OpenPCDet văng lỗi ở bước tạo info nếu file nhãn trống
            empty += 1
            continue
        xyzi = np.zeros((len(pts), 4), np.float32)
        xyzi[:, :min(4, pts.shape[1])] = pts[:, :4]
        i = f"{len(rows):06d}"
        np.save(out / "points" / f"{i}.npy", rotate(xyzi, {"x": 0, "y": 0, "yaw": 0}, turn)[0])
        (out / "labels" / f"{i}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        ids[split[fid]].append(i)
        rows.append([i, split[fid], fid, fr.get("group"), fr.get("situation", ""), len(lines)])
    if not rows:
        shutil.rmtree(out)
        raise ValueError("Không còn frame nào có nhãn để xuất.")
    for s, v in ids.items():
        (out / "ImageSets" / f"{s}.txt").write_text("".join(f"{i}\n" for i in v))
    with (out / "index.csv").open("w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([["id", "split", "frame", "scene", "situation", "boxes"], *rows])
    names = sorted(sizes)
    (out / "custom_dataset.yaml").write_text(YAML % "\n".join(f"    '{n}': '{KITTI.get(n, 'Van')}'," for n in names), encoding="utf-8")
    guide(out, ids, names, count, sizes, len(bad & set(ds["frames"])), empty, all(f.get("split") for f in use.values()))
    return {"train": len(ids["train"]), "val": len(ids["val"]), "boxes": sum(count.values()), "classes": names,
            "skipped_invalid": len(bad & set(ds["frames"])), "skipped_empty": empty}


def guide(out, ids, names, count, sizes, invalid, empty, kept_split):
    lines = ["# Train bằng OpenPCDet", "", f"{len(ids['train'])} frame train, {len(ids['val'])} frame val. Bỏ {invalid} frame checker báo lỗi, {empty} frame không có nhãn nào.", "",
             "1. Chép `points`, `labels`, `ImageSets` vào `OpenPCDet/data/custom/`.",
             "2. Chép `custom_dataset.yaml` đè lên `OpenPCDet/tools/cfgs/dataset_configs/custom_dataset.yaml`.",
             "3. Ở thư mục OpenPCDet: `python -m pcdet.datasets.custom.custom_dataset create_custom_infos tools/cfgs/dataset_configs/custom_dataset.yaml`",
             "4. Trong file cấu hình model, điền `CLASS_NAMES` và cỡ anchor theo bảng dưới:", "",
             "```yaml", f"CLASS_NAMES: {names}", "```", "",
             "| Lớp | Hộp train | Hộp val | Dài × rộng × cao trung bình (m) |", "|---|---|---|---|"]
    lines += [f"| {n} | {count['train', n]} | {count['val', n]} | " + " × ".join(f"{v:.2f}" for v in np.mean(sizes[n], axis=0)) + " |" for n in names]
    lines += ["", "## Lưu ý", "",
              "- Phần chấm sẵn của OpenPCDet theo KITTI: các lớp cùng tên KITTI trong `MAP_CLASS_TO_KITTI` bị gộp khi chấm. Lớp KITTI không có (trâu, xích lô…) dồn vào `Van`, nên AP của `Van` không phải AP của xe van.",
              "- Tập val ở đây cũng là dữ liệu có vật chèn. Muốn biết model có tốt lên ngoài đời không thì phải chấm trên dữ liệu thật."]
    if not kept_split:
        lines.append("- Val được chia theo cảnh nền, nhưng vật chèn có thể lấy từ cùng một vật quét ở cả hai tập, nên điểm val dễ cao hơn thật. Bộ tạo bằng `collection.py` không bị việc này.")
    if not ids["val"]:
        lines.append("- **Không có tập val** vì bộ chỉ có một cảnh. Thêm cảnh khác trước khi chấm.")
    (out / "HUONG_DAN.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
