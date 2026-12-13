"""p1p2web.py — P1–P2 bản web: ghép vật chèn lên ảnh camera ngay trong trình duyệt, không Blender, không GLB.

Bản desktop dựng ảnh bằng Blender với mô hình GLB. Ở đây mỗi vật chèn là một khối 3D đơn giản theo lớp (xe: thân + cabin + bánh,
người: chân + thân + đầu, ...; vật dựng từ mô hình 3D thì dùng đúng lưới của nó), tô bóng Lambert, có bóng đổ trên mặt đường
và bị che bởi vật thật theo độ sâu LiDAR. Kết quả là ảnh minh hoạ "Fast Preview", không phải ảnh dựng chân thực.
Giao diện Studio gọi đúng các đường /api/p1p2/* như khi chạy dưới bản P1–P2 của desktop.
"""
import hashlib
import io
import json
import math
from urllib.parse import parse_qs

import numpy as np

import app
import mesh
from cvatio import _depth_grid, mesh_world

VERSION = "web-preview"
SNAPS: dict = {}   # token -> query của frame đã tính (giữ vài chục cái gần nhất)
KEEP = 40
DARK, GLASS = (28, 28, 30), (40, 52, 62)
PAINT = {"car": (150, 155, 160), "truck": (205, 205, 200), "bus": (190, 60, 45), "trailer": (180, 180, 175),
         "construction_vehicle": (225, 170, 40), "emergency": (235, 235, 235), "police": (30, 40, 80),
         "motorcycle": (160, 30, 30), "bicycle": (40, 90, 160), "pedestrian": (60, 70, 110), "child": (200, 80, 80),
         "traffic_cone": (240, 110, 30), "barrier": (220, 220, 215), "debris": (110, 95, 80), "pushable_pullable": (120, 110, 90)}
SKIN = (205, 160, 130)


def _part(v, f, col):
    return v, f, col


def proxy(label: str, l: float, w: float, h: float):
    """Các khối (V, F, màu) của một vật theo lớp, gốc ở giữa đáy, trục x = hướng đầu xe. Kích thước đúng hộp l × w × h."""
    lab, paint = label.lower(), PAINT.get(label.lower().split(".")[-1], (130, 130, 130))
    B = mesh._box
    if any(k in lab for k in ("car", "truck", "bus", "trailer", "construction", "emergency", "police", "van")):
        wheel = min(0.45, h * 0.28)
        parts = [_part(*B((-l / 2, -w / 2, wheel * 0.6), (l / 2, w / 2, h * (0.55 if "car" in lab else 0.85))), paint)]
        if "car" in lab or "police" in lab:   # cabin kính lùi về sau
            parts.append(_part(*B((-l * 0.32, -w * 0.44, h * 0.55), (l * 0.2, w * 0.44, h)), GLASS))
        else:
            parts.append(_part(*B((l * 0.3, -w * 0.47, h * 0.5), (l / 2 + 0.01, w * 0.47, h * 0.8)), GLASS))   # kính trước
            parts.append(_part(*B((-l / 2, -w / 2, h * 0.85), (l / 2, w / 2, h)), paint))
        for sx in (-0.33, 0.33):
            for sy in (-1, 1):
                parts.append(_part(*B((l * sx - wheel, sy * w / 2 - 0.12 * sy - 0.12, 0), (l * sx + wheel, sy * w / 2 - 0.12 * sy + 0.12, wheel * 2)), DARK))
        return parts
    if any(k in lab for k in ("pedestrian", "child", "person", "adult")):
        s, jeans = h / 1.75, (45, 55, 80)   # tỉ lệ theo người cao 1,75 m
        return [_part(*B((-0.07 * s, -0.17 * s, 0), (0.07 * s, -0.03 * s, 0.85 * s)), jeans),
                _part(*B((-0.07 * s, 0.03 * s, 0), (0.07 * s, 0.17 * s, 0.85 * s)), jeans),
                _part(*mesh._ellipsoid((0, 0, 1.12 * s), (0.11 * s, 0.2 * s, 0.3 * s), 6), paint),
                _part(*B((-0.05 * s, -0.27 * s, 0.8 * s), (0.05 * s, -0.19 * s, 1.38 * s)), paint),
                _part(*B((-0.05 * s, 0.19 * s, 0.8 * s), (0.05 * s, 0.27 * s, 1.38 * s)), paint),
                _part(*mesh._ellipsoid((0, 0, 1.6 * s), (0.1 * s, 0.09 * s, 0.12 * s), 6), SKIN)]
    if any(k in lab for k in ("bicycle", "motorcycle")):
        wheel = min(0.35, h * 0.3)
        return [_part(*B((-l / 2, -0.04, 0), (-l / 2 + 2 * wheel, 0.04, 2 * wheel)), DARK),
                _part(*B((l / 2 - 2 * wheel, -0.04, 0), (l / 2, 0.04, 2 * wheel)), DARK),
                _part(*B((-l * 0.3, -w * 0.25, wheel), (l * 0.3, w * 0.25, h * 0.6)), paint),
                _part(*B((-l * 0.15, -w * 0.3, h * 0.6), (l * 0.1, w * 0.3, h)), (60, 60, 70))]
    if "cone" in lab:
        return [_part(*mesh._prism(mesh._circle(max(w, l) / 2, 10), 0, h * 0.15), paint),
                _part(*mesh._prism(mesh._circle(max(w, l) / 3, 10), h * 0.15, h * 0.6), paint),
                _part(*mesh._prism(mesh._circle(max(w, l) / 6, 10), h * 0.6, h), (240, 240, 240))]
    return [_part(*B((-l / 2, -w / 2, 0), (l / 2, w / 2, h)), paint)]


def world_parts(b: dict):
    """Khối của vật chèn trong toạ độ LiDAR."""
    if isinstance(b.get("mesh"), str):
        V, F = mesh_world(b)
        return [(V, F, PAINT.get(b["label"], (150, 120, 95)))]
    c, s, out = math.cos(b["yaw"]), math.sin(b["yaw"]), []
    for V, F, col in proxy(b["label"], b["length"], b["width"], b["height"]):
        u, v, w = V[:, 0], V[:, 1], V[:, 2] - b["height"] / 2
        out.append((np.column_stack([b["x"] + c * u - s * v, b["y"] + s * u + c * v, b["z"] + w]), F, col))
    return out


def composite(path: str, cam: dict, boxes: list[dict], occ, kind: str):
    """(JPEG, bản ghi từng vật) cho một camera. kind: after = ghép, overlay = ghép + khung hộp, original = ảnh gốc."""
    from PIL import Image, ImageDraw, ImageFilter
    img = Image.open(path).convert("RGB")
    W, H = img.size
    K, R, t = np.array(cam["K"]), np.array(cam["R"]), np.array(cam["t"])
    syn = [b for b in boxes if b.get("synthetic")]
    depth = _depth_grid(occ, K, R, t, W, H) if occ is not None and len(occ) else None
    photo = np.asarray(img, dtype=np.float32)
    shadow, layer, ids = Image.new("L", img.size), Image.new("RGBA", img.size), Image.new("L", img.size)
    sd, ld, idd = ImageDraw.Draw(shadow), ImageDraw.Draw(layer), ImageDraw.Draw(ids)
    light = np.array([0.3, 0.2, 0.93])
    tris, records = [], []
    for k, b in enumerate(syn):
        rec = {"object_id": k + 1, "class": b["label"], "asset": "mesh:" + b["mesh"] if isinstance(b.get("mesh"), str) else "proxy:" + b["label"]}
        c0 = np.array([b["x"], b["y"], b["z"]]) @ R.T + t
        u0 = K @ c0
        if c0[2] < 1 or not (0 <= u0[0] / u0[2] < W and 0 <= u0[1] / u0[2] < H):
            records.append({**rec, "status": "OUT_OF_VIEW", "visibility_status": "OUT_OF_VIEW"})
            continue
        # bóng đổ: đáy hộp nới ra một chút, tô mờ trên mặt đường
        cy, sy = math.cos(b["yaw"]), math.sin(b["yaw"])
        foot = [(b["x"] + cy * dx - sy * dy, b["y"] + sy * dx + cy * dy, b["z"] - b["height"] / 2) for dx, dy in
                ((-0.55 * b["length"], -0.6 * b["width"]), (0.55 * b["length"], -0.6 * b["width"]), (0.55 * b["length"], 0.6 * b["width"]), (-0.55 * b["length"], 0.6 * b["width"]))]
        q = np.array(foot) @ R.T + t
        if (q[:, 2] > 1).all():
            p = q @ K.T
            sd.polygon([tuple(x) for x in p[:, :2] / p[:, 2:]], fill=150)
        # màu theo độ sáng ảnh quanh vật, để khối không quá chói trên ảnh tối
        x0, y0 = int(u0[0] / u0[2]), int(u0[1] / u0[2])
        near = photo[max(0, y0 - 60):y0 + 60, max(0, x0 - 60):x0 + 60].mean() / 128 if photo.size else 1
        hid = tot = 0
        for V, F, col in world_parts(b):
            Q = V @ R.T + t
            for f in F:
                q = Q[f]
                if (q[:, 2] < 1).any():
                    continue
                n, cen = np.cross(q[1] - q[0], q[2] - q[0]), q.mean(0)
                n = n / (np.linalg.norm(n) + 1e-9)
                tot += 1
                p = K @ cen
                uu, vv = p[0] / p[2], p[1] / p[2]
                if depth is not None and 0 <= uu < W and 0 <= vv < H and depth[int(vv // 8), int(uu // 8)] < cen[2] - 0.7:
                    hid += 1
                    continue
                nw = n @ R   # pháp tuyến về toạ độ LiDAR để chiếu sáng từ trên trời
                k_l = 0.45 + 0.55 * abs(nw @ light)
                k_l *= min(1.3, max(0.55, near))
                pp = q @ K.T
                tris.append((cen[2], [tuple(x) for x in pp[:, :2] / pp[:, 2:]], tuple(min(255, int(c * k_l)) for c in col), k + 1))
        frac = hid / tot if tot else 1.0
        st = "FULLY_OCCLUDED_ESTIMATED" if frac > 0.95 else "PARTIALLY_OCCLUDED_ESTIMATED" if frac > 0.1 else "NO_OCCLUSION_DETECTED"
        records.append({**rec, "status": st, "visibility_status": st, "occluded": frac > 0.1, "occlusion_fraction": round(frac, 3)})
    for z, poly, col, oid in sorted(tris, key=lambda e: -e[0]):
        ld.polygon(poly, fill=col + (255,))
        idd.polygon(poly, fill=oid)
    counts = np.bincount(np.asarray(ids).ravel(), minlength=len(syn) + 1)
    for r in records:
        if r["status"] != "OUT_OF_VIEW":
            r["visible_pixels"] = int(counts[r["object_id"]])
    if kind != "original":
        base = Image.composite(Image.new("RGB", img.size), img, shadow.filter(ImageFilter.GaussianBlur(6)).point(lambda v: v * 0.55))
        layer = layer.filter(ImageFilter.SMOOTH)   # mép bớt răng cưa
        img = Image.alpha_composite(base.convert("RGBA"), layer).convert("RGB")
        if kind == "overlay":
            from cvatio import project_boxes
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=90)
            return project_boxes(io.BytesIO(buf.getvalue()), cam, boxes, ("box",)), records
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    return buf.getvalue(), records


def _scene(token: str):
    q = SNAPS.get(token)
    if q is None:
        raise app.Oops("Ảnh ghép đã hết hạn, đang tính lại.", "This composite expired; recomputing.")
    args = app.play_args(q)
    pts0, g, scene, boxes = app.play_memo(*args)[:4]
    return app.frame_cams(app.get_ds(args[0])["frames"][args[1]]), boxes, pts0[g.h > app.OBST_H[0]]


def remember(query: str) -> str:
    token = "web-" + hashlib.sha1(query.encode()).hexdigest()[:16]
    SNAPS.pop(token, None)
    SNAPS[token] = parse_qs(query)
    while len(SNAPS) > KEEP:
        SNAPS.pop(next(iter(SNAPS)))
    return token


def report(token: str) -> dict:
    cams, boxes, occ = _scene(token)
    recs, per, flags = [], {}, {}
    for c, info in cams.items():
        _, rs = composite(info["path"], info, boxes, occ, "original")
        for r in rs:
            r["camera"] = c
        recs += rs
        vis = sum(r["status"] == "NO_OCCLUSION_DETECTED" and r.get("visible_pixels", 0) > 30 for r in rs)
        part = sum(r["status"] == "PARTIALLY_OCCLUDED_ESTIMATED" and r.get("visible_pixels", 0) > 30 for r in rs)
        per[c], flags[c] = {"visible": vis, "partial": part}, {"changed": bool(vis + part)}
    n = sum(1 for b in boxes if b.get("synthetic"))
    seen = {r["object_id"] for r in recs if r.get("visible_pixels", 0) > 30}
    return {"version": VERSION, "records": recs, "per_camera": per, "cameras": flags, "synthetic_count": n, "rendered_unique_objects": len(seen)}


def rgb(token: str, camera: str, kind: str) -> bytes:
    cams, boxes, occ = _scene(token)
    if camera not in cams:
        raise KeyError("camera")
    if kind == "original":
        return open(cams[camera]["path"], "rb").read()
    return composite(cams[camera]["path"], cams[camera], boxes, occ, kind)[0]


def handle(method: str, path: str):
    """Trả (code, body, ctype) cho /api/p1p2/*, hoặc None nếu không phải đường của P1–P2."""
    u, _, qs = path.partition("?")
    q = {k: v[0] for k, v in parse_qs(qs).items()}
    try:
        if u == "/api/p1p2/version":
            return 200, json.dumps({"version": VERSION}).encode(), "application/json"
        if u == "/api/p1p2/manual-catalog":
            return 200, b"{}", "application/json"
        if u == "/api/p1p2/render":
            return 200, json.dumps(report(q.get("token", ""))).encode(), "application/json"
        if u == "/api/p1p2/rgb":
            return 200, rgb(q.get("token", ""), q.get("camera", ""), q.get("kind", "after")), "image/jpeg"
    except app.Oops as e:
        return 410, json.dumps({"error": str(e)}, ensure_ascii=False).encode(), "application/json"
    except (KeyError, ValueError) as e:
        return 400, json.dumps({"error": f"Thiếu hoặc sai tham số: {e}"}, ensure_ascii=False).encode(), "application/json"
    return 404, b'{"error":"not found"}', "application/json"
