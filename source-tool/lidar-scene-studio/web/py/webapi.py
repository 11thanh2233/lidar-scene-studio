"""webapi.py — lớp nối giữa giao diện web và pipeline; chạy trong trình duyệt bằng Pyodide (và chạy được trên máy để tự kiểm).

Người dùng đưa dữ liệu của họ vào (zip CVAT 3D, KITTI, nuScenes gốc, file .pcd/.bin rời), đặt thêm vật, rồi tải về
zip nhập được vào CVAT. Không có gì rời khỏi máy người dùng: mọi file đọc tại chỗ.

Một "phiên" giữ: bộ dữ liệu đã mở, kho vật nguồn cắt từ chính dữ liệu đó, mặt đất và điểm của vài frame gần nhất.
"Công thức" (recipe) do giao diện giữ: {frames: {id: [pick, ...]}, weather, seed} và gửi lại mỗi lần cần tính.

  python3 webapi.py   # tự kiểm
"""
from __future__ import annotations

import io
import json
import math
import zipfile
from collections import Counter, OrderedDict

import numpy as np

import adapters
import core
import insert
import mesh
import validate
import weather
from core import OBST_H, in_box, recount, rng_m

VIEW_M = 60.0
CAM_ORDER = ["CAM_FRONT_LEFT", "CAM_FRONT", "CAM_FRONT_RIGHT", "CAM_BACK_LEFT", "CAM_BACK", "CAM_BACK_RIGHT"]
MAX_BANK_FRAMES = 60   # ponytail: kho vật nguồn chỉ quét tối đa chừng này frame (lấy thưa đều) để trình duyệt không chờ lâu
S: dict = {}           # phiên làm việc hiện tại


# ---------------------------------------------------------------- nguồn file
class Source:
    """Mọi file người dùng đưa vào, gộp chung một không gian tên; file nằm trong zip đọc trực tiếp, không giải nén ra đĩa."""

    def __init__(self, entries):
        self.items = {}  # tên tương đối -> (zipfile | None, đường dẫn hoặc tên trong zip)
        for name, path in entries:
            if name.lower().endswith(".zip"):
                z = zipfile.ZipFile(path)
                for n in z.namelist():
                    if not n.endswith("/"):
                        self.items[n] = (z, n)
            else:
                self.items[name] = (None, path)

    def names(self, *suffix):
        return sorted(n for n in self.items if n.lower().endswith(suffix))

    def read(self, name) -> bytes:
        z, ref = self.items[name]
        if z is not None:
            return z.read(ref)
        with open(ref, "rb") as f:
            return f.read()


def parse_pcd(buf: bytes) -> np.ndarray:
    """PCD (ascii hoặc binary) -> mảng N×4 float32: x, y, z, intensity. Không có intensity thì lấy độ xám của rgb, không có nữa thì 1."""
    head, pos = {}, 0
    while True:
        end = buf.index(b"\n", pos)
        line = buf[pos:end].decode("ascii", "replace").strip()
        pos = end + 1
        if line and not line.startswith("#"):
            key, _, val = line.partition(" ")
            head[key.upper()] = val.split()
            if key.upper() == "DATA":
                break
    fields, kind = [f.lower() for f in head["FIELDS"]], head["DATA"][0].lower()
    count = [int(c) for c in head.get("COUNT", ["1"] * len(fields))]
    n = int(head["POINTS"][0]) if "POINTS" in head else int(head["WIDTH"][0]) * int(head.get("HEIGHT", ["1"])[0])
    if kind == "ascii":
        a = np.array(buf[pos:].split(), dtype=np.float64).reshape(n, sum(count))
        cols, k = {}, 0
        for f, c in zip(fields, count):
            cols[f] = a[:, k]
            k += c
        rgb = cols["rgb"].astype(np.float32).view(np.uint32) if "rgb" in cols else None
    elif kind == "binary":
        code = {("F", 4): "<f4", ("F", 8): "<f8", ("U", 1): "u1", ("U", 2): "<u2", ("U", 4): "<u4", ("I", 1): "i1", ("I", 2): "<i2", ("I", 4): "<i4"}
        dt = np.dtype([(f"{f}_{i}", code[(t.upper(), int(s))], (c,) if c > 1 else ()) for i, (f, t, s, c) in
                       enumerate(zip(fields, head["TYPE"], head["SIZE"], count))])
        a = np.frombuffer(buf, dt, count=n, offset=pos)
        cols = {f: a[f"{f}_{i}"] for i, f in enumerate(fields)}
        rgb = cols["rgb"].view(np.uint32) if "rgb" in cols and cols["rgb"].dtype.itemsize == 4 else None
    else:
        raise ValueError("File PCD nén (binary_compressed) chưa đọc được. Lưu lại ở dạng binary hoặc ascii rồi thử lại.")
    inten = next((cols[k] for k in ("intensity", "i", "reflectance") if k in cols), None)
    if inten is None:
        inten = ((rgb >> 16 & 255) + (rgb >> 8 & 255) + (rgb & 255)) / 3.0 if rgb is not None else np.ones(n)
    out = np.column_stack([cols["x"], cols["y"], cols["z"], inten]).astype(np.float32)
    return out[np.isfinite(out[:, :3]).all(1)]


def parse_bin(buf: bytes, dim: int | None = None) -> np.ndarray:
    """File .bin float32: 4 cột (KITTI) hoặc 5 cột (nuScenes: thêm ring). Không biết trước thì đoán theo cột thứ 5."""
    a = np.frombuffer(buf, np.float32)
    if dim is None:
        five = a.reshape(-1, 5) if a.size % 5 == 0 else None
        ring_like = five is not None and np.allclose(five[:200, 4], np.round(five[:200, 4])) and five[:, 4].max() < 256
        dim = 5 if ring_like or a.size % 4 else 4
    return a.reshape(-1, dim)


def _read_frame(ref, fr):
    """Bộ đọc đăng ký vào core.READERS: 'web:<tên file trong nguồn>'. Giữ vài frame gần nhất trong bộ nhớ."""
    cache = S["pts"]
    if ref not in cache:
        buf = S["src"].read(ref) if ref in S["src"].items else S["mem"][ref]
        cache[ref] = parse_pcd(buf) if ref.lower().endswith(".pcd") else parse_bin(buf, fr.get("dim"))
        while len(cache) > 6:
            cache.popitem(last=False)
    cache.move_to_end(ref)
    return cache[ref]


core.READERS["web"] = _read_frame


# ---------------------------------------------------------------- nhận định dạng
def _stem(name: str) -> str:
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    return base[:-8] if base.endswith(".pcd.bin") else base.rsplit(".", 1)[0]


def _load_datumaro(src: Source, frames: dict, notes: list):
    """Nhãn Datumaro 3D (annotations/*.json): cuboid_3d với position, rotation (rad), scale; khớp frame theo tên."""
    for name in src.names(".json"):
        if "related_images/" in name:
            continue
        try:
            doc = json.loads(src.read(name))
        except ValueError:
            continue
        if not isinstance(doc, dict) or "items" not in doc or "categories" not in doc:
            continue
        labels = [x["name"] for x in doc["categories"].get("label", {}).get("labels", [])]
        tilted = 0
        for item in doc["items"]:
            key = str(item.get("id", "")).replace("\\", "/").rsplit("/", 1)[-1]  # tên frame có thể chứa dấu chấm, nên thử nguyên tên trước
            fr = frames.get(key) or frames.get(_stem(key))
            if fr is None:
                continue
            for a in item.get("annotations", []):
                if a.get("type") != "cuboid_3d":
                    continue
                (x, y, z), (rx, ry, rz), (l, w, h) = a["position"], a["rotation"], a["scale"]
                tilted += abs(rx) > 0.05 or abs(ry) > 0.05
                at = a.get("attributes", {})
                b = {"x": x, "y": y, "z": z, "length": l, "width": w, "height": h, "yaw": core.wrap(rz), "label": labels[a["label_id"]]}
                if at.get("origin") == "synthetic":
                    b["synthetic_in"] = True  # vật chèn từ lần xuất trước: giữ nhãn, không dùng làm vật nguồn
                if at.get("track_id") is not None:
                    b["track"] = at["track_id"]
                fr["boxes"].append(b)
        if tilted:
            notes.append(f"{tilted} cuboid có nghiêng quanh trục x hoặc y; bản web chỉ giữ góc xoay quanh trục đứng.")
        return name
    return None


def _open_pcd_set(src: Source, notes: list) -> dict:
    """Zip CVAT 3D (pointcloud/*.pcd + related_images + nhãn Datumaro 3D) hoặc các file .pcd/.bin rời."""
    frames = {}
    for name in src.names(".pcd", ".bin"):
        if "related_images/" in name:
            continue
        fid = _stem(name)
        frames[fid] = {"id": fid, "bin": "web:" + name, "boxes": [], "group": None, "source": "real", "name": name, "images": []}
    for name in src.names(".jpg", ".jpeg", ".png", ".json"):
        parts = name.replace("\\", "/").split("/")
        if "related_images" in parts[:-1]:
            fid = parts[parts.index("related_images") + 1].rsplit("_", 1)[0]
            if fid in frames:
                frames[fid]["images"].append(name)
    labels = _load_datumaro(src, frames, notes)
    return {"format": "Zip CVAT 3D (Datumaro 3D)" if labels else "File point cloud rời, chưa có nhãn", "frames": frames}


def _open_nuscenes(src: Source, notes: list) -> dict:
    """Bộ nuScenes gốc: thư mục v1.0-*/ chứa các bảng JSON, cạnh thư mục samples/. Dùng chung bộ đọc với bản máy bàn (adapters.nusc)."""
    meta = next(n for n in src.items if n.replace("\\", "/").endswith("sample_data.json"))
    base = meta[:-len("sample_data.json")]                  # ".../v1.0-mini/"
    root = base[:-1].rsplit("/", 1)[0] + "/" if "/" in base[:-1] else ""

    class IO:
        table = staticmethod(lambda name: json.loads(src.read(base + name + ".json")))
        exists = staticmethod(lambda filename: root + filename in src.items)
        path = staticmethod(lambda filename: "web:" + root + filename)

    ds = adapters.nusc(None, base[:-1].rsplit("/", 1)[-1], extra=True, io=IO)
    for fid, fr in ds["frames"].items():
        # group để trống cho kho vật nguồn (chỉ loại vật của chính frame đích); tên scene giữ ở seq cho quỹ đạo và thứ tự
        fr.update(id=fid, seq=fr["group"], group=None, name=f"{fr['group']} · {fid[:8]}", images=[])
    if not ds["frames"]:
        raise ValueError("Thấy bảng nuScenes nhưng không thấy file samples/LIDAR_TOP nào đi kèm. Hãy chọn cả thư mục gốc của bộ dữ liệu.")
    return {"format": "nuScenes gốc (" + base[:-1].rsplit("/", 1)[-1] + ")", "frames": ds["frames"]}


def _kitti_calib(text: str):
    rows = {k.strip(): np.array(v.split(), float) for k, _, v in (ln.partition(":") for ln in text.splitlines()) if v.strip()}
    Tr = rows.get("Tr_velo_to_cam", rows.get("Tr_velo_cam")).reshape(3, 4)
    R0 = rows.get("R0_rect", rows.get("R_rect", np.eye(3).ravel()))[:9].reshape(3, 3)
    return R0 @ Tr[:, :3], R0 @ Tr[:, 3]  # camera đã chỉnh = A · p_lidar + t


def _kitti_boxes(text: str, A, t) -> list:
    """label_2: lớp, cắt, che, alpha, bbox(4), h w l, x y z (tâm ĐÁY hộp, hệ camera), ry. Đổi về hệ LiDAR (x trước, y trái, z lên)."""
    out = []
    for ln in text.splitlines():
        f = ln.split()
        if len(f) < 15 or f[0] == "DontCare":
            continue
        h, w, l, x, y, z, ry = (float(v) for v in f[8:15])
        p = np.linalg.solve(A, np.array([x, y - h / 2, z]) - t)  # tâm hộp: trục y của camera hướng xuống nên lùi nửa chiều cao
        out.append({"x": float(p[0]), "y": float(p[1]), "z": float(p[2]), "length": l, "width": w, "height": h,
                    "yaw": core.wrap(-ry - math.pi / 2), "label": f[0]})
    return out


def _open_kitti(src: Source, notes: list) -> dict:
    """KITTI: velodyne/*.bin (x y z phản xạ), label_2/*.txt, calib/*.txt. Thiếu calib thì không đổi được nhãn về hệ LiDAR."""
    frames, by = {}, lambda folder: {_stem(n): n for n in src.items if f"/{folder}/" in "/" + n.replace("\\", "/")}
    labels, calib, miss = by("label_2"), by("calib"), 0
    for fid, name in sorted(by("velodyne").items()):
        if not name.lower().endswith(".bin"):
            continue
        boxes = []
        if fid in labels and fid in calib:
            boxes = _kitti_boxes(src.read(labels[fid]).decode("utf-8", "replace"), *_kitti_calib(src.read(calib[fid]).decode("utf-8", "replace")))
        else:
            miss += fid in labels
        frames[fid] = {"id": fid, "bin": "web:" + name, "dim": 4, "boxes": boxes, "group": None, "source": "real", "name": name, "images": []}
    if miss:
        notes.append(f"{miss} frame có nhãn nhưng thiếu file calib nên nhãn chưa đổi được về hệ LiDAR và bị bỏ qua.")
    notes.append("KITTI chỉ gán nhãn vật nằm trong tầm nhìn camera trước; phía sau xe không có nhãn nên vật đặt ở đó không được kiểm tra chồng với xe thật.")
    return {"format": "KITTI (velodyne + label_2)", "frames": frames, "forward": "x"}


def open_dataset(entries) -> dict:
    """entries: [(tên tương đối do trình duyệt cung cấp, đường dẫn đọc được)]. Trả bản tóm tắt cho giao diện."""
    src, notes = Source(entries), []
    S.clear()
    S.update(src=src, mem={}, pts=OrderedDict(), ground={}, bank=None, road=False)
    low = ["/" + n.replace("\\", "/").lower() for n in src.items]
    if any(n.endswith("/sample_data.json") for n in low):
        ds = _open_nuscenes(src, notes)
    elif any("/velodyne/" in n and n.endswith(".bin") for n in low):
        ds = _open_kitti(src, notes)
    elif src.names(".pcd", ".bin"):
        ds = _open_pcd_set(src, notes)
    else:
        raise ValueError("Không thấy file point cloud nào (.pcd hoặc .bin) trong dữ liệu vừa chọn.")
    if not ds["frames"]:
        raise ValueError("Không đọc được frame nào.")
    S["ds"] = {"name": "web", "_root": "/", **ds}
    set_forward(ds.get("forward", "y"))
    return summary(notes)


def set_forward(axis: str):
    """Trục tiến của xe mang cảm biến trong hệ LiDAR: "y" (nuScenes) hoặc "x" (KITTI). Quyết định hướng của vùng cấm quanh xe."""
    S["forward"] = "x" if axis == "x" else "y"
    core.EGO["yaw"] = 0.0 if S["forward"] == "x" else math.pi / 2


def summary(notes=()) -> dict:
    ds = S["ds"]
    frames = ds["frames"]
    classes = Counter(b["label"] for f in frames.values() for b in f["boxes"])
    order = sorted(frames, key=lambda k: (str(frames[k].get("seq")), frames[k].get("ts", 0), k))
    first = core.read_pts(ds, frames[order[0]])
    if not classes:
        notes = [*notes, "Dữ liệu chưa có nhãn nên không có vật nguồn cắt từ dữ liệu: chỉ đặt được vật từ mô hình 3D."]
    if len(frames) == 1:
        notes = [*notes, "Chỉ có một frame: vật nguồn phải lấy từ frame khác, nên chỉ đặt được vật từ mô hình 3D."]
    return {"format": ds["format"], "frames": [{"id": k, "name": frames[k].get("name", k), "boxes": len(frames[k]["boxes"])} for k in order],
            "classes": classes.most_common(), "labels": sum(classes.values()), "points": int(len(first)),
            "rings": bool(first.shape[1] >= 5), "poses": all("pose" in f for f in frames.values()),
            "images": sum(len([n for n in f.get("images", []) if not n.endswith(".json")]) for f in frames.values()),
            "meshes": mesh.names(), "notes": list(notes), "forward": S.get("forward", "y")}


# ---------------------------------------------------------------- tính một frame
def _ground(ds, fr, pts, boxes, **kw):
    """Mặt đất của frame gốc, nhớ lại theo frame: đây là phần tính nặng nhất và không đổi khi đặt thêm vật."""
    key = (fr["id"], tuple(sorted(kw.items())))
    if key not in S["ground"]:
        g = core.ground(ds, fr, pts, boxes, **kw)
        if not S.get("road") and g.exact is None:
            g.on_road = lambda b: True  # không có bản đồ: "trên đường" chỉ là ước lượng hình học, mặc định không chặn
        S["ground"][key] = g
    return S["ground"][key]


insert.ground = _ground  # insert_one gọi ground() cho frame đích mỗi lần đặt; ở web thì dùng bản đã nhớ


def bank(tick=None):
    """Kho vật nguồn cắt từ nhãn của chính dữ liệu đã mở. Dựng một lần, có báo tiến độ."""
    if S["bank"] is None:
        ds, out = S["ds"], []
        ids = [k for k, f in ds["frames"].items() if f["boxes"]]
        ids = ids[::max(1, math.ceil(len(ids) / MAX_BANK_FRAMES))]
        for i, fid in enumerate(ids):
            fr = ds["frames"][fid]
            real = dict(fr, boxes=[b for b in fr["boxes"] if not b.get("synthetic_in")])
            out += insert.build_bank({"frames": {fid: real}, "_root": "/"})
            if tick:
                tick("Dựng kho vật nguồn từ dữ liệu của bạn", i + 1, len(ids))
        S["bank"] = (out, Counter(d["box"]["label"] for d in out))
    return S["bank"]


def palette(tick=None) -> list:
    """Các lớp đặt được, cho thanh vật phẩm: lớp cắt từ dữ liệu (kèm kích thước điển hình và các khoảng cách có vật nguồn)
    rồi tới lớp mô hình 3D. Khoảng cách cần cho giao diện báo trước chỗ nào đặt được."""
    donors, freq = bank(tick) if any(f["boxes"] for f in S["ds"]["frames"].values()) else ([], Counter())
    out = []
    for label, n in freq.most_common():
        mine = [d["box"] for d in donors if d["box"]["label"] == label]
        out.append({"label": label, "kind": "data", "count": n,
                    "size": [round(float(np.median([b[k] for b in mine])), 2) for k in ("length", "width", "height")],
                    "ranges": sorted(round(math.hypot(b["x"], b["y"]), 1) for b in mine)})
    for name in mesh.names():
        V, _ = mesh.get(name)
        out.append({"label": name, "kind": "mesh", "count": None, "size": [round(float(v), 2) for v in np.ptp(V, axis=0)], "ranges": []})
    return out


def set_options(road: bool):
    """road=True: bắt vật phải nằm trên vùng lái được (ước lượng từ point cloud khi không có bản đồ)."""
    S["road"], S["ground"] = bool(road), {}


def _wx(wx: dict | None) -> dict | None:
    if not wx or wx.get("model") in (None, "none"):
        return None
    c = lambda k, d, lo, hi: min(max(float(wx.get(k, d)), lo), hi)
    return {"model": wx["model"], "v": c("v", 50, 20, 600), "rate": c("rate", 25, 1, 200), "p": c("p", 0.3, 0.05, 0.9),
            "wet": c("wet", 1, 0, 1), "spray": c("spray", 0, 0, 1),
            "rings": c("rings", 2, 0, 16), "sector": c("sector", 30, 0, 180), "ghosts": c("ghosts", 300, 0, 5000),
            "snow": c("snow", 2, 0.1, 20)}


def compute(fid: str, picks: list, wx: dict | None = None, seed: int = 42, tick=None):
    """Cảnh của một frame sau khi đặt các vật trong picks và áp thời tiết. Trả (điểm gốc, điểm mới, hộp, hộp bị bỏ, nhật ký, mặt đất)."""
    ds = S["ds"]
    fr = ds["frames"][fid]
    pts0 = core.read_pts(ds, fr)
    g, log, why = _ground(ds, fr, pts0, fr["boxes"]), [], Counter()
    if picks:
        need = any(p.get("label") not in mesh.names() for p in picks)
        donors, freq = bank(tick) if need else ([], Counter())
        scene, boxes, dropped = insert.insert_one(ds, fid, donors, freq, "p1", 0, seed, why=why, picks=picks, log=log)
    else:
        scene, (boxes, dropped) = pts0, recount(pts0, fr["boxes"])
    wx = _wx(wx)
    if wx:
        scene, _ = weather.simulate(scene, boxes, wx.pop("model"), np.random.default_rng(seed), **wx)
        boxes, lost = recount(scene, boxes)
        dropped = dropped + lost
    obst = pts0[g.h > OBST_H[0]]
    for i, b in enumerate(boxes):
        if b.get("synthetic"):  # cùng phép kiểm của validate.py: mặt đất và vật cản lấy từ frame GỐC
            b["codes"], _ = validate.check_box(b, [o for j, o in enumerate(boxes) if j != i], g, obst, scene, {})
    return pts0, scene, boxes, dropped, log, g


def _box(b: dict) -> dict:
    keys = ("x", "y", "z", "length", "width", "height", "yaw")
    out = {k: round(float(b[k]), 3) for k in keys}
    out.update(label=b["label"], syn=bool(b.get("synthetic")), n=int(b.get("n_pts", 0)), dist=round(rng_m(b), 1))
    for k in ("pick", "codes", "free", "pose", "mesh", "track", "dr", "spin"):
        if b.get(k) is not None:
            out[k] = b[k]
    return out


def frame(fid: str, picks: list, wx: dict | None = None, seed: int = 42, tick=None) -> dict:
    """Mọi thứ giao diện cần để vẽ một frame. Điểm: float32 [x, y, z, intensity 0–1, chủ] với chủ = số thứ tự vật chèn (0 = cảnh)."""
    pts0, scene, boxes, dropped, log, g = compute(fid, picks, wx, seed, tick)
    keep = (np.abs(scene[:, :2]).max(1) < VIEW_M + 20) & (np.linalg.norm(scene[:, :3], axis=1) > 1.0)
    p = scene[keep]
    owner = np.zeros(len(p), np.float32)
    syn = [b for b in boxes if b.get("synthetic")]
    for i, b in enumerate(syn):
        owner[in_box(p, b)] = i + 1
    hi = np.percentile(p[:, 3], 99) if len(p) else 1.0
    buf = np.column_stack([p[:, :3], np.clip(p[:, 3] / max(hi, 1e-6), 0, 1), owner]).astype("<f4")
    zones = np.where(g.road, 1, np.where(g.walk, 2, 0)).astype(np.uint8)
    return {"points": buf.tobytes(), "count": int(len(p)), "boxes": [_box(b) for b in boxes],
            "dropped": [_box(b) for b in dropped], "log": log, "ground": g.g.astype("<f4").tobytes(),
            "ground_shape": list(g.g.shape), "ground_cell": g.gc, "zones": zones.tobytes(), "zones_n": int(zones.shape[0]),
            "points_before": int(len(pts0)), "points_after": int(len(scene))}


def suggest(fid: str, k: int, labels: list, seed: int, existing: list, tick=None) -> list:
    """Gợi ý tự động: k vị trí ngẫu nhiên đặt được, trả về dưới dạng vị trí đặt tay để người dùng sửa tiếp."""
    ds = S["ds"]
    fr = ds["frames"][fid]
    pts0 = core.read_pts(ds, fr)
    g, rng = _ground(ds, fr, pts0, fr["boxes"]), np.random.default_rng([seed, len(existing)])
    donors, freq = bank(tick)
    pool = [c for c in (labels or list(freq)) if c in freq or c in mesh.names()]
    if not pool:
        return []
    cells = np.argwhere(g.road if g.road.any() else g.walk)
    cells = cells[np.hypot(*(cells + 0.5 - g.road.shape[0] / 2).T) > 5]  # không gợi ý sát xe mang cảm biến
    if not len(cells):
        return []
    tries = [{"x": float(c[0] + 0.5 - g.road.shape[0] / 2), "y": float(c[1] + 0.5 - g.road.shape[0] / 2), "label": str(rng.choice(pool)), "yaw": None}
             for c in cells[rng.choice(len(cells), size=min(len(cells), k * 6), replace=False)]]
    out = []
    for t in tries:  # thử lần lượt để vật sau tránh vật trước
        if len(out) == k:
            break
        log = []
        insert.insert_one(ds, fid, donors, freq, "p1", 0, seed, picks=[*existing, *out, t], log=log)
        if log[-1]["placed"]:
            out.append(t)
    # chỉ giữ gợi ý mà máy chấm không báo lỗi (máy chấm so với frame gốc nên đôi khi chặt hơn lúc đặt)
    boxes = compute(fid, [*existing, *out])[2]
    bad = {b["pick"] - len(existing) for b in boxes if b.get("synthetic") and any(c.startswith("E") for c in b.get("codes", []))}
    return [t for i, t in enumerate(out) if i not in bad]


def trajectory(fid: str, a, b, n: int, label: str, extra: dict | None = None) -> dict:
    """Quỹ đạo thẳng đều qua n frame (cần pose từng frame): trả {id frame: pick}, chung mã track và kích thước hộp."""
    pts = insert.trajectory(S["ds"], fid, a, b, n)
    base = {"label": label, "track": int(abs(hash((fid, tuple(a), tuple(b), label))) % 10 ** 9), **(extra or {})}
    if label and label not in mesh.names():
        r = math.hypot(*a)
        same = [d["box"] for d in bank()[0] if d["box"]["label"] == label]
        if same:
            q = min(same, key=lambda q: abs(math.hypot(q["x"], q["y"]) - r))
            base["size"] = [round(q[k], 3) for k in ("length", "width", "height")]
    return {k: {**base, **p} for k, p in pts.items() if max(abs(p["x"]), abs(p["y"])) <= VIEW_M}


# ---------------------------------------------------------------- xuất
def pcd_xyzi(pts: np.ndarray) -> bytes:
    """PCD nhị phân x y z intensity: giữ nguyên intensity của người dùng, CVAT đọc được."""
    body = np.ascontiguousarray(pts[:, :4], dtype="<f4")
    head = ("# .PCD v0.7 - Point Cloud Data file format\nVERSION 0.7\nFIELDS x y z intensity\nSIZE 4 4 4 4\nTYPE F F F F\n"
            f"COUNT 1 1 1 1\nWIDTH {len(body)}\nHEIGHT 1\nVIEWPOINT 0 0 0 1 0 0 0\nPOINTS {len(body)}\nDATA binary\n")
    return head.encode("ascii") + body.tobytes()


HOWTO = """Nhập vào CVAT (bản 2.84 trở lên để có hình chiếu cuboid lên ảnh camera)

1. Tạo task mới. Ở phần nhãn, mở tab Raw và dán nội dung file labels.json.
2. Ở phần chọn file, tải lên task.zip rồi bấm Submit.
3. Mở task, chọn Actions > Upload annotations, định dạng "Datumaro 3D 1.0", chọn annotations.zip.
4. Trong job, dùng Filters với origin == synthetic để chỉ xem vật chèn.

recipe.json là công thức: mở lại trong LiDAR Scene Studio cùng bộ dữ liệu gốc để dựng lại đúng kết quả này.

---
Import into CVAT (2.84 or later for cuboid projection onto camera images)

1. Create a new task. In the labels section open the Raw tab and paste labels.json.
2. In the file section upload task.zip, then Submit.
3. Open the task, Actions > Upload annotations, format "Datumaro 3D 1.0", choose annotations.zip.
4. In the job, use Filters with origin == synthetic to see only inserted objects.
"""


def export(recipe: dict, only_edited: bool = False, tick=None) -> dict:
    """Zip task CVAT 3D + zip nhãn Datumaro 3D + khai báo nhãn để dán vào CVAT. recipe: {frames: {id: [pick]}, weather, seed}."""
    ds, picks, seed = S["ds"], recipe.get("frames", {}), int(recipe.get("seed", 42))
    frames = ds["frames"]
    order = sorted(frames, key=lambda k: (str(frames[k].get("seq")), frames[k].get("ts", 0), k))
    order = [k for k in order if picks.get(k)] if only_edited else order
    if not order:
        raise ValueError("Chưa có frame nào để xuất.")
    names, items, n_syn, images = sorted({b["label"] for f in frames.values() for b in f["boxes"]}
                                         | {p["label"] for v in picks.values() for p in v if p.get("label")}), [], 0, 0
    task, ann = io.BytesIO(), io.BytesIO()
    with zipfile.ZipFile(task, "w", zipfile.ZIP_STORED) as z:
        for n, fid in enumerate(order):
            _, scene, boxes, _, _, _ = compute(fid, picks.get(fid) or [], recipe.get("weather"), seed)
            z.writestr(f"pointcloud/{fid}.pcd", pcd_xyzi(scene))
            for name in frames[fid].get("images", []):  # ảnh bối cảnh và file thông số camera đi theo nguyên vẹn
                z.writestr(f"related_images/{fid}_pcd/{name.rsplit('/', 1)[-1]}", S["src"].read(name))
                images += not name.endswith(".json")
            cams = frames[fid].get("cams", {})  # nuScenes gốc: ảnh 6 camera kèm thông số để CVAT chiếu cuboid lên ảnh
            for k, cam in enumerate(sorted(cams, key=lambda c: (CAM_ORDER.index(c) if c in CAM_ORDER else 99, c))):
                c, arc = cams[cam], f"related_images/{fid}_pcd/{k + 1}_{cam}.jpg"
                z.writestr(arc, S["src"].read(c["path"].partition(":")[2]))
                z.writestr(arc + ".json", json.dumps({"name": arc.rsplit("/", 1)[-1], "meta": {"sensorsData": {
                    "intrinsicMatrix": [v for row in c["K"] for v in row],
                    "extrinsicMatrix": [v for row, tv in zip(c["R"], c["t"]) for v in (*row, tv)]}}}))
                images += 1
            for b in boxes:
                if b["label"] not in names:
                    names.append(b["label"])
            n_syn += sum(bool(b.get("synthetic")) for b in boxes)
            items.append({"id": fid, "attr": {"frame": n}, "point_cloud": {"path": ""}, "annotations": [
                {"id": k, "type": "cuboid_3d", "group": 0, "label_id": names.index(b["label"]),
                 "attributes": {"occluded": False, "origin": "synthetic" if b.get("synthetic") or b.get("synthetic_in") else "real",
                                **({"track_id": b["track"], "keyframe": True} if b.get("track") is not None else {})},
                 "position": [round(float(b[a]), 3) for a in "xyz"], "rotation": [0.0, 0.0, round(float(b["yaw"]), 4)],
                 "scale": [round(float(b[a]), 3) for a in ("length", "width", "height")]} for k, b in enumerate(boxes)]})
            if tick:
                tick("Đóng gói từng frame", n + 1, len(order))
    doc = {"info": {}, "categories": {"label": {"labels": [{"name": x, "parent": "", "attributes": ["origin"]} for x in names],
                                                "attributes": []}}, "items": items}
    with zipfile.ZipFile(ann, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("annotations/default.json", json.dumps(doc))
    origin = {"name": "origin", "mutable": False, "input_type": "select", "default_value": "real", "values": ["real", "synthetic"]}
    labels = json.dumps([{"name": x, "type": "cuboid", "attributes": [origin]} for x in names], ensure_ascii=False, indent=1)
    bundle = io.BytesIO()  # một file duy nhất để tải về: hai zip CVAT cần, khai báo nhãn, công thức và hướng dẫn nhập
    with zipfile.ZipFile(bundle, "w", zipfile.ZIP_STORED) as z:
        z.writestr("task.zip", task.getvalue())
        z.writestr("annotations.zip", ann.getvalue())
        z.writestr("labels.json", labels)
        z.writestr("recipe.json", json.dumps({"app": "lidar-scene-studio", "version": 1, **recipe}, ensure_ascii=False, indent=1))
        z.writestr("HUONG-DAN.txt", HOWTO)
    return {"task": task.getvalue(), "annotations": ann.getvalue(), "bundle": bundle.getvalue(),
            "labels": labels,
            "frames": len(order), "cuboids": sum(len(i["annotations"]) for i in items), "synthetic": n_syn, "images": images}


# ---------------------------------------------------------------- cảnh mẫu
def sample(n_frames: int = 4, seed: int = 7) -> dict:
    """Cảnh mẫu dựng bằng hình học, để thử ngay khi chưa có dữ liệu: đường thẳng, hai dãy nhà, xe đỗ và xe chạy, cảm biến 32 vòng.
    Mỗi frame xe mang cảm biến tiến 2 m. Không dùng dữ liệu của ai nên phát hành tự do được."""
    rng = np.random.default_rng(seed)
    el = np.radians(np.linspace(-30.0, 10.0, 32))
    az = np.linspace(-math.pi, math.pi, 900, endpoint=False)
    E, A = np.meshgrid(el, az, indexing="ij")
    dirs = np.column_stack([(np.cos(E) * np.cos(A)).ravel(), (np.cos(E) * np.sin(A)).ravel(), np.sin(E).ravel()])
    ring = np.repeat(np.arange(32), len(az)).astype(np.float32)
    cars = [(-3.2, y, rng.choice([0.0, math.pi])) for y in (-22, -12, 9, 21, 34)] + [(3.2, y, 0.0) for y in (-28, -6, 15, 30)]
    walls = [((-14, -60, -1.8), (-9, 60, 6.0)), ((9, -60, -1.8), (14, 60, 6.0))]
    S.clear()
    S.update(src=Source([]), mem={}, pts=OrderedDict(), ground={}, bank=None, road=False)
    frames = {}
    for k in range(n_frames):
        ego = 2.0 * k  # xe tiến theo +y
        V, F, off, boxes = [], [], 0, []
        gv, gf = mesh._box((-80, -80, -1.85), (80, 80, -1.8))
        parts = [(gv - [0, 0, 0], gf)] + [mesh._box((a[0], a[1] - ego, a[2]), (b[0], b[1] - ego, b[2])) for a, b in walls]
        for x, y, yaw in cars:
            L, W, H = 4.4, 1.9, 1.6
            v, f = mesh._box((-L / 2, -W / 2, 0), (L / 2, W / 2, H))
            c, s = math.cos(yaw + math.pi / 2), math.sin(yaw + math.pi / 2)
            parts.append((v @ np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]]) + [x, y - ego, -1.8], f))
            if abs(y - ego) < 55:
                boxes.append({"x": float(x), "y": float(y - ego), "z": -1.0, "length": L, "width": W, "height": H,
                              "yaw": core.wrap(yaw + math.pi / 2), "label": "car"})
        for v, f in parts:
            V.append(v)
            F.append(f + off)
            off += len(v)
        t = mesh.cast(np.vstack(V), np.vstack(F), dirs)
        hit = np.isfinite(t) & (t < 70)
        pts = np.column_stack([dirs[hit] * (t[hit] + rng.normal(0, 0.015, int(hit.sum())))[:, None],
                               rng.uniform(5, 40, int(hit.sum())), ring[hit]]).astype(np.float32)
        fid = f"mau_{k:03d}"
        S["mem"][fid + ".bin"] = pts.tobytes()
        # group để trống: kho vật nguồn chỉ loại vật của chính frame đích (bản máy bàn loại cả scene, hợp với bộ nhiều scene)
        frames[fid] = {"id": fid, "bin": f"web:{fid}.bin", "dim": 5, "boxes": boxes, "group": None, "seq": "mau", "source": "real", "name": fid,
                       "images": [], "ts": 0.5 * k, "pose": {"R": np.eye(3).tolist(), "t": [0.0, ego, 0.0]}}
    S["ds"] = {"name": "mau", "_root": "/", "format": "Cảnh mẫu dựng sẵn", "frames": frames}
    set_forward("y")
    return summary(["Cảnh mẫu dựng bằng hình học để thử nhanh; xe là khối hộp."])


# ---------------------------------------------------------------- tự kiểm
def demo():
    # PCD: ghi rồi đọc lại ra đúng số; ascii cũng đọc được
    a = np.array([[1, 2, 3, 0.5], [4, 5, 6, 0.25]], np.float32)
    assert np.allclose(parse_pcd(pcd_xyzi(a)), a)
    txt = b"VERSION 0.7\nFIELDS x y z\nSIZE 4 4 4\nTYPE F F F\nCOUNT 1 1 1\nWIDTH 2\nHEIGHT 1\nPOINTS 2\nDATA ascii\n1 2 3\n4 5 6\n"
    assert np.allclose(parse_pcd(txt), [[1, 2, 3, 1], [4, 5, 6, 1]])
    assert parse_bin(np.zeros(40, np.float32).tobytes(), 5).shape == (8, 5)
    # cảnh mẫu: mở, đặt một con bò và một xe lấy từ frame khác, xuất, rồi mở lại file vừa xuất
    info = sample(3)
    assert len(info["frames"]) == 3 and info["classes"][0][0] == "car" and info["poses"]
    fid = info["frames"][0]["id"]
    picks = [{"x": 0.0, "y": 14.0, "label": "cow", "yaw": 0.0}, {"x": 3.2, "y": 6.0, "label": "car", "yaw": None}]
    out = frame(fid, picks)
    syn = [b for b in out["boxes"] if b["syn"]]
    assert [l["placed"] for l in out["log"]] == [True, True] and len(syn) == 2 and all(b["n"] >= 5 for b in syn)
    assert len(out["points"]) == out["count"] * 20
    ex = export({"frames": {fid: picks}, "seed": 42})
    assert ex["frames"] == 3 and ex["synthetic"] == 2
    import os
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        for name in ("task", "annotations"):
            open(os.path.join(d, name + ".zip"), "wb").write(ex[name])
        back = open_dataset([(n + ".zip", os.path.join(d, n + ".zip")) for n in ("task", "annotations")])
        assert back["format"].startswith("Zip CVAT 3D") and len(back["frames"]) == 3 and dict(back["classes"])["cow"] == 1
        again = frame(fid, [])
        assert again["points_after"] == out["points_after"] and sum(b["label"] == "cow" for b in again["boxes"]) == 1
        assert not bank()[1].get("cow")  # vật chèn từ lần xuất trước không quay lại làm vật nguồn
    print("OK")


if __name__ == "__main__":
    demo()
