"""cvatio.py — đọc/ghi dữ liệu 3D theo các định dạng CVAT nhận: file PCD, zip task (pointcloud/*.pcd + ảnh bối cảnh
+ thông số camera) và nhãn Datumaro 3D 1.0. Chỉ cần numpy, để chạy được cả trong trình duyệt (Pyodide)."""
from __future__ import annotations

import io
import json
import math
import zipfile
from pathlib import Path

import numpy as np

from core import box_R, read_pts


def pcd_bytes(pts: np.ndarray) -> bytes:
    """PCD nhị phân x y z rgb (xám theo intensity, thang log như bin_to_pcd của Day 13). Bỏ cột ring nếu có:
    CVAT đọc .bin với giả định 4 float nên file 5 float của nuScenes phải đi qua đây."""
    g = np.where(pts[:, 3] <= 0, 40, 40 + 215 * np.minimum(1, np.log1p(np.maximum(pts[:, 3], 0)) / math.log1p(50))).astype(np.uint32)
    body = np.zeros(len(pts), dtype=[("x", "<f4"), ("y", "<f4"), ("z", "<f4"), ("rgb", "<u4")])
    body["x"], body["y"], body["z"], body["rgb"] = pts[:, 0], pts[:, 1], pts[:, 2], (g << 16) | (g << 8) | g
    head = ("# .PCD v0.7 - Point Cloud Data file format\nVERSION 0.7\nFIELDS x y z rgb\nSIZE 4 4 4 4\nTYPE F F F U\n"
            f"COUNT 1 1 1 1\nWIDTH {len(pts)}\nHEIGHT 1\nVIEWPOINT 0 0 0 1 0 0 0\nPOINTS {len(pts)}\nDATA binary\n")
    return head.encode("ascii") + body.tobytes()


CVAT_ORIGIN = {"name": "origin", "mutable": False, "input_type": "select", "default_value": "real", "values": ["real", "synthetic"]}


CAM_ORDER = ["CAM_FRONT_LEFT", "CAM_FRONT", "CAM_FRONT_RIGHT", "CAM_BACK_LEFT", "CAM_BACK", "CAM_BACK_RIGHT"]


def rotation(b: dict) -> list[float]:
    """Góc Euler [rx, ry, rz] cho cuboid CVAT. Hộp chỉ có yaw thì giữ đúng [0, 0, yaw] như cũ.

    Hộp nghiêng: tách R = Rx·Ry·Rz (thứ tự XYZ mặc định của three.js mà CVAT dùng).
    ponytail: chưa đối chiếu trên CVAT thật; góc nghiêng ≤ ~6° nên sai thứ tự chỉ lệch bậc hai.
    """
    if not (b.get("pitch") or b.get("roll")):
        return [0.0, 0.0, round(b["yaw"], 4)]
    R = box_R(b)
    ry = math.asin(max(-1.0, min(1.0, R[0, 2])))
    return [round(math.atan2(-R[1, 2], R[2, 2]), 4), round(ry, 4), round(math.atan2(-R[0, 1], R[0, 0]), 4)]


def project_boxes(path, cam: dict, boxes: list[dict]) -> bytes:
    """Ảnh camera (JPEG) có khung dây của mọi cuboid chiếu lên: vật thật nét mảnh xanh, vật chèn nét đậm cam kèm tên lớp.
    Mặt trước của hộp có dấu chéo. cam = {K, R, t} với p_cam = R p_lidar + t."""
    from PIL import Image, ImageDraw, ImageFont
    img = Image.open(path).convert("RGB")
    d, (W, H) = ImageDraw.Draw(img), img.size
    K, R, t, near = np.array(cam["K"]), np.array(cam["R"]), np.array(cam["t"]), 1.0
    try:
        font = ImageFont.load_default(size=30)
    except TypeError:  # Pillow < 10.1
        font = ImageFont.load_default()
    # 8 góc: chỉ số = 4*(phía sau) + 2*(bên phải) + (trên); cạnh đáy, cạnh nóc, cạnh đứng, rồi hai đường chéo mặt trước
    sign = np.array([[sx, sy, sz] for sx in (1, -1) for sy in (1, -1) for sz in (-1, 1)]) / 2
    edges = [(0, 2), (2, 6), (6, 4), (4, 0), (1, 3), (3, 7), (7, 5), (5, 1), (0, 1), (2, 3), (4, 5), (6, 7), (0, 3), (1, 2)]
    for b in sorted(boxes, key=lambda b: bool(b.get("synthetic"))):  # vật chèn vẽ sau cùng để nằm trên
        P = (sign * [b["length"], b["width"], b["height"]]) @ box_R(b).T + [b["x"], b["y"], b["z"]]
        Q = P @ R.T + t
        segs = []
        for i, j in edges:
            a, e = Q[i], Q[j]
            if a[2] < near and e[2] < near:
                continue
            if a[2] < near:  # cắt đoạn thẳng tại mặt phẳng gần, không thì điểm sau camera chiếu ra vô nghĩa
                a = e + (a - e) * (e[2] - near) / (e[2] - a[2])
            elif e[2] < near:
                e = a + (e - a) * (a[2] - near) / (a[2] - e[2])
            ua, ue = K @ a, K @ e
            segs.append((ua[0] / ua[2], ua[1] / ua[2], ue[0] / ue[2], ue[1] / ue[2]))
        xs, ys = [v for g in segs for v in g[::2]], [v for g in segs for v in g[1::2]]
        if not segs or max(xs) < 0 or min(xs) > W or max(ys) < 0 or min(ys) > H:
            continue
        syn = bool(b.get("synthetic"))
        for g in segs:
            d.line(g, fill=(235, 104, 52) if syn else (80, 170, 255), width=5 if syn else 2)
        if syn:
            d.text((min(max(min(xs), 4), W - 200), min(max(min(ys) - 38, 4), H - 40)), b["label"], fill=(235, 104, 52), font=font,
                   stroke_width=3, stroke_fill=(0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    return buf.getvalue()


def cvat(ds, out: Path, limit: int | None = None, images: dict | None = None, bake: bool = False):
    """Ghi task.zip (pointcloud/*.pcd) và annotations.zip (Datumaro 3D 1.0).
    images = {id frame: {tên camera: {path, K, R, t} hoặc đường dẫn ảnh}} thì kèm ảnh bối cảnh theo bố cục của CVAT:
    related_images/<tên file pcd>_pcd/<ảnh>; tên ảnh đánh số để CVAT xếp trước-trái, trước, trước-phải, rồi ba ảnh sau.
    Camera có thông số (K, R, t) thì mỗi ảnh kèm file <ảnh>.json (kiểu Supervisely: meta.sensorsData với intrinsicMatrix
    3x3 và extrinsicMatrix 3x4 LiDAR -> camera). CVAT từ 2.84 đọc file này và tự chiếu cuboid lên ảnh, cập nhật khi sửa cuboid.
    bake=True (cho CVAT cũ hơn): không ghi file thông số mà vẽ sẵn hình chiếu lên ảnh bằng project_boxes; hình vẽ là tĩnh.
    Trong CVAT: tạo task 3D từ task.zip, rồi Actions -> Upload annotations -> "Datumaro 3D 1.0" -> annotations.zip.
    Mỗi cuboid mang thuộc tính origin = real | synthetic; CVAT chỉ giữ nếu nhãn của task khai báo thuộc tính CVAT_ORIGIN."""
    out.mkdir(parents=True, exist_ok=True)
    labels = sorted({b["label"] for f in ds["frames"].values() for b in f["boxes"]})
    items = []
    # Có thời điểm (ts) thì xếp frame theo scene rồi theo thời gian và đánh số tên file: CVAT xếp frame theo tên,
    # nên một quỹ đạo qua nhiều frame mới phát lại được như video. Không có ts thì giữ cách đặt tên cũ.
    timed = all("ts" in f for f in ds["frames"].values())
    order = sorted(ds["frames"].items(), key=lambda kv: (str(kv[1].get("group")), kv[1].get("ts", 0), kv[0]))[:limit]
    with zipfile.ZipFile(out / "task.zip", "w", zipfile.ZIP_STORED) as z:
        for n, (fid, fr) in enumerate(order):
            stem = f"{n:04d}_{fid}" if timed else fid
            z.writestr(f"pointcloud/{stem}.pcd", pcd_bytes(read_pts(ds, fr)))
            cams = (images or {}).get(fid) or fr.get("cams") or {}
            for k, name in enumerate(sorted(cams, key=lambda c: (CAM_ORDER.index(c) if c in CAM_ORDER else 99, c))):
                cam = cams[name] if isinstance(cams[name], dict) else {"path": cams[name]}
                arc = f"related_images/{stem}_pcd/{k + 1}_{name}{Path(cam['path']).suffix}"
                if "K" in cam and bake:
                    z.writestr(arc, project_boxes(cam["path"], cam, fr["boxes"]))
                    continue
                z.write(cam["path"], arc)
                if "K" in cam:
                    ext = [v for row, tv in zip(cam["R"], cam["t"]) for v in (*row, tv)]
                    z.writestr(arc + ".json", json.dumps({"name": Path(arc).name, "meta": {"sensorsData": {
                        "intrinsicMatrix": [v for row in cam["K"] for v in row], "extrinsicMatrix": ext}}}))
            items.append({"id": stem, "attr": {"frame": n}, "point_cloud": {"path": ""}, "annotations": [
                {"id": k, "type": "cuboid_3d", "group": 0, "label_id": labels.index(b["label"]),
                 "attributes": {"occluded": False, "origin": "synthetic" if b.get("synthetic") else "real",
                                # CVAT chỉ gộp thành track khi có cả track_id lẫn keyframe
                                **({"track_id": b["track"], "keyframe": True} if b.get("track") is not None else {})},
                 "position": [round(b[a], 3) for a in "xyz"], "rotation": rotation(b),
                 "scale": [round(b[a], 3) for a in ("length", "width", "height")]} for k, b in enumerate(fr["boxes"])]})
    doc = {"info": {}, "categories": {"label": {"labels": [{"name": n, "parent": "", "attributes": ["origin"]} for n in labels],
                                                "attributes": []}}, "items": items}
    with zipfile.ZipFile(out / "annotations.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("annotations/default.json", json.dumps(doc))
    return len(items), sum(len(i["annotations"]) for i in items)
