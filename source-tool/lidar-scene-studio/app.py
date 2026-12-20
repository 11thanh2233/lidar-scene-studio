"""app.py — ứng dụng web chạy trên máy cho trọn quy trình LiDAR Scene Studio, không cần gõ lệnh pipeline.

  python3 app.py            # rồi mở http://localhost:8932

Năm màn hình: Dữ liệu -> Tạo lô -> Kết quả -> Duyệt, và Thử nhanh. Giao diện nằm ở app.html.
Mọi phép tính gọi lại đúng các hàm của insert.py / weather.py / validate.py / tools.py.
Mỗi lô lưu ở runs/<mã lô>/ (dataset, checks.csv, summary.json, reviews.csv, file xuất).
Thử nhanh xuất thẳng sang CVAT không qua lô; hai file zip của lần xuất gần nhất nằm ở runs/quick/.
Chỉ dùng thư viện chuẩn cho phần web; server chỉ nghe trên 127.0.0.1.
Dữ liệu người dùng (data/, runs/, meshes/, settings.json) nằm ở STUDIO_HOME nếu có, không thì cạnh file này;
bản đóng gói (desktop.py) đặt STUDIO_HOME là thư mục dữ liệu người dùng của hệ điều hành (desktop.user_data()).
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # để chạy được với python3 -I

import argparse
import base64
import csv
import hashlib
import json
import math
import os
import pickle
import re
import secrets
import shutil
import threading
import time
import traceback
import urllib.error
import urllib.request
from collections import Counter
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlencode, urlparse

import numpy as np

import core
import insert
import maps
import mesh
import scenespec
import assistant
import prompter
import support
import tools
import validate
import weather
from core import OBST_H, _abs, ground, in_box, load_ds, read_pts, recount, rng_m
from support import Oops

ROOT = Path(__file__).resolve().parent              # mã, app.html, ui/, scenarios/ (chỉ đọc)
HOME = Path(os.environ.get("STUDIO_HOME") or ROOT)  # dữ liệu người dùng (ghi được)
DATA, RUNS = HOME / "data", HOME / "runs"
mesh.DIR, maps.CACHE = HOME / "meshes", DATA / "mapcache"   # chạy từ mã nguồn thì trùng chỗ cũ
SETTINGS = HOME / "settings.json"
P1P2 = None   # desktop.py điền khi đóng gói kèm P1–P2: {"on", "mesh", "photo", "error"}
support.HOME = HOME
UI_TYPES = {".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon"}
VIEW_M = 60.0
MAX_PICKS = 12   # số vị trí đặt tay tối đa mỗi scene
MAX_QUICK = 200  # số scene tối đa của một lần xuất thẳng từ Thử nhanh
QUICK = RUNS / "quick"   # hai file zip của lần xuất gần nhất từ Thử nhanh, ghi đè mỗi lần
QUICK_FILES = ("task.zip", "annotations.zip")
MEM: dict = {}   # point cloud vừa tính, cho cvatio đọc qua đường dẫn "mem:<id frame>" mà không phải ghi ra đĩa
core.READERS["mem"] = lambda key, fr: MEM[key]
RUN_ID = re.compile(r"^[0-9]{4}-[0-9]{6}-(b0|p1)$")
FILES = {"cvat/task.zip", "cvat/annotations.zip", "REPORT.md", "checks.csv", "reviews.csv", "balance/balance.png", "dataset_card.md"}
SCENARIOS = ROOT / "scenarios"   # các bản mô tả cảnh mẫu (scenespec.py)
MCP_LOG = RUNS / "mcp_calls.jsonl"   # mcp_server.py ghi, màn Nhật ký MCP đọc
REVIEW_FIELDS = ["reviewer", "scene", "verdict", "reasons", "seconds", "note"]
COMPUTE = threading.Lock()   # trình duyệt mở nhiều kết nối nên server đa luồng; phép tính tương tác thì chạy lần lượt
JOB = {"id": None, "stage": "", "done": 0, "total": 0, "cancel": False}
_cache: dict = {}
PORT = 8932
CVAT = "http://localhost:8080"   # CVAT chạy trên máy; đổi bằng --cvat hoặc ở Cài đặt
CVAT_OK = re.compile(r"http://(localhost|127\.0\.0\.1)(:[0-9]+)?")   # cookie phiên CVAT không được rời máy này
CVAT_ONLINE = re.compile(r"https://[A-Za-z0-9.-]+(:[0-9]+)?")   # CVAT online (ví dụ app.cvat.ai): đăng nhập bằng token, không dùng cookie
TLS = threading.local()   # ngôn ngữ của yêu cầu đang xử lý (header X-Lang), cho L()
IMPORT = {"busy": False, "stage": "", "error": "", "error_en": "", "done": ""}   # nhập bộ dữ liệu nuScenes chạy nền, giao diện hỏi lại


def L(vi: str, en: str) -> str:
    """Câu báo cho giao diện theo ngôn ngữ của yêu cầu đang xử lý (luồng nền nhận ngôn ngữ lúc bắt đầu việc)."""
    return en if getattr(TLS, "lang", "vi") == "en" else vi


# ---------------------------------------------------------------- dữ liệu
def cached(key, path: Path, make):
    """Nhớ kết quả theo (khoá, thời điểm sửa file)."""
    stamp = path.stat().st_mtime
    if _cache.get(key, (None,))[0] != stamp:
        _cache[key] = (stamp, make())
    return _cache[key][1]



def dataset_names() -> list[str]:
    return sorted(p.name for p in DATA.glob("*.json"))


def ds_path(name: str) -> Path:
    """Đường dẫn của bộ dữ liệu; tên lạ thì báo lỗi dễ hiểu, không lộ đường dẫn trên máy."""
    if name not in dataset_names():
        raise Oops(f"Không có bộ dữ liệu “{name}”.", f"Dataset “{name}” not found.")
    return DATA / name


def get_ds(name: str) -> dict:
    p = ds_path(name)
    return cached(("ds", name), p, lambda: load_ds(p))


def ds_summary(name: str) -> dict:
    def make():
        ds = get_ds(name)
        frames = list(ds["frames"].values())
        classes = Counter(b["label"] for f in frames for b in f["boxes"])
        return {"name": name, "frames": len(frames), "scenes": len({f.get("group") for f in frames}),
                "labels": sum(classes.values()), "classes": classes.most_common(),
                "has_map": bool(ds.get("map_root")), "has_seg": any(f.get("seg") for f in frames)}
    return cached(("sum", name), ds_path(name), make)


def bank_cache_file(name: str) -> Path:
    """File kho vật đã dựng trên đĩa. Tên gồm dấu vân tay của bộ dữ liệu (thời điểm sửa, cỡ file) và của mã dựng kho
    (insert.py, core.py), nên sửa bộ dữ liệu hay sửa thuật toán thì tự dựng lại, file cũ bị xoá."""
    st = ds_path(name).stat()
    code = b"".join((ROOT / f).read_bytes() for f in ("insert.py", "core.py") if (ROOT / f).is_file()) or support.VERSION.encode()
    tag = hashlib.sha256(f"{st.st_mtime_ns}:{st.st_size}".encode() + code).hexdigest()[:16]
    return DATA / "bankcache" / f"{name}.{tag}.pkl"


def own_bank(name: str) -> list[dict]:
    """Kho vật của riêng bộ dữ liệu này, kể cả mẫu người dùng đã loại. Dựng một lần rồi lưu xuống data/bankcache/: mở app lần sau đọc lại
    trong chừng một giây thay vì dựng lại 12–20 giây."""
    def make():  # ponytail: bộ trên ~800 frame thì lấy thưa cho thử nhanh và đặt tay (đặt tay cần nhiều vật nguồn để khớp hướng); lô ngẫu nhiên luôn dùng kho đầy đủ
        f = bank_cache_file(name)
        if f.is_file():
            try:
                with f.open("rb") as fh:
                    return pickle.load(fh)   # file do chính app ghi trong thư mục dữ liệu của người dùng
            except Exception as e:  # file hỏng (tắt máy giữa lúc ghi): dựng lại
                support.log_exception("server", "bank.cache", e)
        ds = get_ds(name)
        every = max(1, len(ds["frames"]) // 400)
        bank = insert.build_bank(ds, fids=insert.bank_frames(ds, every) if every > 1 else None)
        f.parent.mkdir(parents=True, exist_ok=True)
        for old in f.parent.glob(f"{name}.*.pkl"):
            old.unlink(missing_ok=True)
        tmp = f.with_suffix(".tmp")
        with tmp.open("wb") as fh:
            pickle.dump(bank, fh, protocol=pickle.HIGHEST_PROTOCOL)
        tmp.replace(f)   # ghi xong mới đổi tên: không để lại file dở
        return bank
    return cached(("bank", name), ds_path(name), make)


# ---- kho mượn: một bộ dữ liệu lấy thêm mẫu vật từ kho của bộ khác cùng loại cảm biến
def sources_path(name: str) -> Path:
    return DATA / f"{name}.sources"   # như .exclude: đuôi không phải .json nên không bị nhận nhầm là bộ dữ liệu


def bank_sources(name: str) -> list[str]:
    """Các bộ dữ liệu mà bộ này mượn mẫu (chỉ những bộ còn trên máy)."""
    p = sources_path(name)
    try:
        v = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else []
    except ValueError:
        v = []
    have = set(dataset_names())
    return [x for x in v if isinstance(x, str) and x in have and x != name]


def sensor_sig(name: str) -> dict:
    """Dấu hiệu nhận loại cảm biến từ frame đầu: số cột, thang cường độ, số điểm mỗi frame."""
    def make():
        ds = get_ds(name)
        pts = read_pts(ds, next(iter(ds["frames"].values())))
        return {"cols": int(pts.shape[1]), "unit": bool(pts.shape[1] > 3 and float(pts[:, 3].max()) <= 1.5), "points": int(len(pts))}
    return cached(("sensor", name), ds_path(name), make)


def sensor_gap(a: str, b: str) -> str | None:
    """Vì sao mẫu của bộ b không dán thẳng được vào bộ a; None = cùng loại cảm biến.
    ponytail: so 3 dấu hiệu của một frame. Hai máy khác nhau mà trùng cả 3 thì lọt; muốn chắc hơn: so số vòng tia."""
    x, y = sensor_sig(a), sensor_sig(b)
    if x["cols"] != y["cols"] or x["unit"] != y["unit"]:
        return L("khác định dạng điểm hoặc thang cường độ", "different point format or intensity scale")
    if not 0.7 <= x["points"] / max(y["points"], 1) <= 1.4:
        return L("mật độ điểm khác nhau ({a} so với {b} điểm mỗi frame)", "different point density ({a} vs {b} points per frame)").format(a=x["points"], b=y["points"])
    return None


def raw_bank(name: str) -> list[dict]:
    """Kho vật đầy đủ của một bộ, kể cả mẫu đã loại: kho riêng, cộng mẫu mượn từ các bộ nguồn (bank_sources).
    Mẫu mượn chỉ lấy lớp mà bộ này có nhãn, bỏ mẫu đã bị loại ở bộ nguồn, và mang mã "bộ nguồn::mã gốc".
    Vật đã có trong kho (cùng mã frame, cùng chỗ đứng: hai bộ chung dữ liệu gốc) thì không lấy lần nữa.
    Tên cảnh (group) giữ nguyên: hai bộ cắt từ cùng một cảnh gốc thì mẫu của cảnh đó vẫn không bị dán ngược vào chính nó."""
    own, src = own_bank(name), bank_sources(name)
    if not src:
        return own
    def make():
        have = {c for c, _ in ds_summary(name)["classes"]}
        # cùng frame, cùng chỗ đứng = cùng một vật (các bộ cắt từ chung dữ liệu gốc dùng chung mã frame; số thứ tự hộp thì có thể lệch)
        same = lambda d: (d["id"].split("#")[0], round(d["box"]["x"], 1), round(d["box"]["y"], 1))
        out, seen = list(own), {same(d) for d in own}
        for other in src:
            ex = excluded(other)
            new = [d for d in own_bank(other) if d["box"]["label"] in have and d["id"] not in ex and same(d) not in seen]
            seen.update(same(d) for d in new)
            out += [{**d, "id": f"{other}::{d['id']}"} for d in new]
        return out
    key = ("bank+", name, tuple((o, ds_path(o).stat().st_mtime, exclude_path(o).stat().st_mtime if exclude_path(o).is_file() else 0) for o in src))
    for old in [k for k in _cache if k[:2] == ("bank+", name) and k != key]:
        _cache.pop(old)
    return cached(key, ds_path(name), make)


def bank_sources_view(name: str) -> dict:
    """Cho giao diện: bộ này đang mượn mẫu của bộ nào, và bộ nào mượn được."""
    have, src = {c for c, _ in ds_summary(name)["classes"]}, bank_sources(name)
    rows = []
    for other in dataset_names():
        if other == name:
            continue
        gap = sensor_gap(name, other)
        labels = Counter({c: n for c, n in ds_summary(other)["classes"] if c in have})
        rows.append({"name": other, "frames": ds_summary(other)["frames"], "on": other in src, "why": gap or (None if labels else L("không có lớp nào trùng", "no class in common")),
                     "labels": labels.most_common(4)})
    return {"dataset": name, "sources": src, "options": rows, "own": len(own_bank(name)), "total": len(raw_bank(name))}


def bank_sources_set(body: dict) -> dict:
    name, want = str(body.get("dataset", "")), body.get("sources")
    ds_path(name)
    if not isinstance(want, list) or not all(isinstance(x, str) for x in want):
        raise Oops("Danh sách bộ nguồn không hợp lệ.", "The list of source datasets is not valid.")
    want = list(dict.fromkeys(want))
    for other in want:
        ds_path(other)
        gap = "trùng chính nó" if other == name else sensor_gap(name, other)
        if gap:
            raise Oops(f"Không mượn mẫu của {other} được: {gap}.", f"Cannot borrow samples from {other}: {gap}.")
    if want:
        sources_path(name).write_text(json.dumps(want), encoding="utf-8")
    else:
        sources_path(name).unlink(missing_ok=True)
    for k in [k for k in _cache if k[:2] in (("brief", name), ("bank+", name))]:   # số mẫu cho AI đọc và kho gộp phải tính lại
        _cache.pop(k)
    _PLAY.clear()
    return bank_sources_view(name)


def exclude_path(name: str) -> Path:
    return DATA / f"{name}.exclude"   # đuôi không phải .json nên không bị nhận nhầm là bộ dữ liệu


def excluded(name: str) -> set[str]:
    """Mã các mẫu người dùng đã loại khỏi kho (nhãn sai, điểm bẩn): mọi lần chèn sau đều bỏ qua."""
    p = exclude_path(name)
    return set(json.loads(p.read_text(encoding="utf-8"))) if p.is_file() else set()


def get_bank(name: str):
    """(kho đã bỏ mẫu bị loại, số mẫu mỗi lớp). Nhớ lại tới khi kho hoặc danh sách loại đổi: trả cùng một danh sách thì
    các bảng tra dựng theo kho (insert._columns, scenespec.donor_size) cũng dùng lại được, khỏi dựng lại ở mỗi lần Thử nhanh."""
    raw, p = raw_bank(name), exclude_path(name)
    stamp = p.stat().st_mtime if p.is_file() else 0
    hit = _cache.get(("bank-", name))
    if hit is None or hit[0] is not raw or hit[1] != stamp:
        ex = excluded(name)
        bank = [d for d in raw if d["id"] not in ex]
        hit = _cache[("bank-", name)] = (raw, stamp, (bank, Counter(d["box"]["label"] for d in bank)))
    return hit[2]


def box_frame(d: dict, cap: int | None = None) -> np.ndarray:
    """Điểm của mẫu trong hệ của hộp: x dọc chiều dài (đầu vật hướng +x), z tính từ đáy hộp, cột 4 = cường độ (0 nếu thiếu)."""
    b, p = d["box"], d["pts"]
    if cap and len(p) > cap:
        p = p[np.random.default_rng(0).choice(len(p), cap, replace=False)]
    c, s = math.cos(-b["yaw"]), math.sin(-b["yaw"])
    u, v = p[:, 0] - b["x"], p[:, 1] - b["y"]
    inten = p[:, 3] if p.shape[1] > 3 else np.zeros(len(p))
    return np.column_stack([c * u - s * v, s * u + c * v, p[:, 2] - (b["z"] - b["height"] / 2), inten]).astype("<f4")


def bank_card(d: dict, ex: set, cap: int | None) -> dict:
    b = d["box"]
    return {"id": d["id"], "label": b["label"], "group": d["group"], "n": len(d["pts"]),
            "dist": round(math.hypot(b["x"], b["y"]), 1), "size": [round(float(b[k]), 2) for k in ("length", "width", "height")],
            # hướng tới cảm biến trong hệ của hộp: cho biết cảm biến đã thấy mặt nào của vật
            "sensor": round(insert.signed(math.atan2(-b["y"], -b["x"]) - b["yaw"]), 3),
            "excluded": d["id"] in ex, "pts": base64.b64encode(box_frame(d, cap).tobytes()).decode()}


def mesh_card(name: str) -> dict:
    """Mô hình 3D dưới dạng thẻ như bank_card: điểm rải trên mặt lưới, để Thư viện vẽ hình nhỏ cạnh mẫu cắt từ scan."""
    if name not in mesh.names():
        raise Oops("Không có mô hình 3D này.", "No such 3D model.")
    P = mesh.surface(name)
    return {"id": "mesh:" + name, "mesh": name, "label": mesh.CLASS.get(name, name), "n": len(P), "dist": None, "sensor": math.pi,
            "size": [round(float(v), 2) for v in np.ptp(mesh.get(name)[0], axis=0)],
            "pts": base64.b64encode(np.column_stack([P, np.zeros(len(P))]).astype("<f4").tobytes()).decode()}


def bank_list(q: dict) -> dict:
    """Một trang của kho mẫu vật, kèm điểm thưa (≤ 400) để vẽ hình nhỏ."""
    name, label, sort = q.get("dataset", [""])[0], q.get("label", [""])[0], q.get("sort", ["pts"])[0]
    raw, ex = raw_bank(name), excluded(name)
    keys = {"pts": lambda d: -len(d["pts"]), "dist": lambda d: math.hypot(d["box"]["x"], d["box"]["y"])}
    if sort not in keys:
        raise ValueError("sort")
    items = sorted((d for d in raw if not label or d["box"]["label"] == label), key=keys[sort])
    off, lim = int(num(q, "offset", 0, 0, 10 ** 7)), int(num(q, "limit", 24, 1, 60))
    return {"total": len(items), "offset": off, "classes": Counter(d["box"]["label"] for d in raw).most_common(),
            "excluded": sum(d["id"] in ex for d in raw), "items": [bank_card(d, ex, 400) for d in items[off:off + lim]]}


def bank_item(name: str, sid: str) -> dict:
    d = next((d for d in raw_bank(name) if d["id"] == sid), None)
    if d is None:
        raise Oops("Không có mẫu này trong kho (bộ dữ liệu đã đổi?).", "This sample is not in the object bank (did the dataset change?).")
    b, p = d["box"], box_frame(d)
    return {**bank_card(d, excluded(name), None), "frame": None if "::" in sid else sid.split("#")[0], "from": sid.split("::")[0] if "::" in sid else None, "vis": b.get("vis"),
            "stats": {"z_top": round(float(p[:, 2].max()), 2), "z_bottom": round(float(p[:, 2].min()), 2),
                      "intensity": round(float(p[:, 3].mean()), 1) if len(p) else None, "ground_gap": round(float(b["z"] - b["height"] / 2 - d["gz"]), 2)}}


def bank_exclude(body: dict) -> dict:
    name, sid = str(body.get("dataset", "")), str(body.get("id", ""))
    if sid not in {d["id"] for d in raw_bank(name)}:
        raise Oops("Không có mẫu này trong kho.", "This sample is not in the object bank.")
    ex = excluded(name)
    (ex.add if body.get("on") else ex.discard)(sid)
    if ex:
        exclude_path(name).write_text(json.dumps(sorted(ex)))
    else:   # không còn mẫu nào bị loại: bỏ file, khỏi để lại file "[]"
        exclude_path(name).unlink(missing_ok=True)
    return {"id": sid, "excluded": sid in ex, "count": len(ex)}


# ---------------------------------------------------------------- bản mô tả cảnh: số liệu cho AI đọc, thử, mẫu
def ds_brief(name: str) -> dict:
    """Thứ AI cần biết về một bộ dữ liệu trước khi viết bản mô tả cảnh. Dựng kho vật nên lần đầu mất chừng 15 giây."""
    def make():
        ds = get_ds(name)
        frames = list(ds["frames"].values())
        words = Counter(w.strip().lower() for f in frames for w in str(f.get("desc", "")).split(",") if w.strip())
        return {**ds_summary(name), "donors": dict(get_bank(name)[1].most_common()), "meshes": mesh.names(), "mesh_class": mesh.CLASS,
                "has_pose": all("pose" in f for f in frames), "locations": sorted({f["location"] for f in frames if f.get("location")}),
                "desc_words": [w for w, _ in words.most_common(80)]}
    return cached(("brief", name), ds_path(name), make)


def spec_bank(name: str, spec: dict, have=()) -> list:
    """Kho vật cho một bản mô tả: bản chỉ dùng mô hình 3D thì không cần dựng kho. have: các vật đã có trong tài liệu;
    vật cắt từ dữ liệu thật trong đó cũng cần kho, nếu không lúc chấm chúng không đặt được và vật mới đè lên chúng."""
    need = any(isinstance(o, dict) and o.get("label") not in mesh.names() for o in [*(spec.get("objects") or []), *have])
    return get_bank(name)[0] if need else []


def find_frames(name: str, where: dict, length: int, limit: int) -> dict:
    ds = get_ds(name)
    spec = {"frames": {"where": where, "length": length, "scenes": 1}}
    errors = scenespec.validate_spec(spec, ds)
    if errors:
        return {"errors": errors}
    segs = scenespec.candidates(spec, ds)
    first = lambda fid: {"frame": fid, "group": ds["frames"][fid].get("group"), "desc": ds["frames"][fid].get("desc", ""),
                         "location": ds["frames"][fid].get("location"), "labels": len(ds["frames"][fid]["boxes"])}
    return {"errors": [], "matching_scenes": len(segs), "length": length, "scenes": [first(s[0]) for s in segs[:limit]]}


def frame_brief(name: str, fid: str, image: bool = False) -> dict:
    """Một frame bằng số: vật có sẵn, đường và chỗ trống theo 9 ô quanh trục xe, mỗi vùng theo nghĩa còn bao nhiêu ô."""
    ds = get_ds(name)
    fr = ds["frames"][fid]
    pts = read_pts(ds, fr)
    g = ground(ds, fr, pts, fr["boxes"])
    fwd = scenespec.forward_yaw(ds)
    c, s_ = math.cos(fwd), math.sin(fwd)
    rel = lambda x, y: (x * c + y * s_, -x * s_ + y * c)   # (phía trước, bên trái) tính bằng mét
    objs = sorted(({"label": b["label"], "ahead_m": round(rel(b["x"], b["y"])[0], 1), "left_m": round(rel(b["x"], b["y"])[1], 1),
                    "dist_m": round(math.hypot(b["x"], b["y"]), 1), "heading_deg": round(math.degrees(insert.signed(b["yaw"] - fwd))),
                    **({"moving": b["moving"]} if "moving" in b else {})} for b in fr["boxes"]), key=lambda o: o["dist_m"])
    m = g.road.shape[0]
    ax = (np.arange(m) + 0.5) * g.c - g.r
    X, Y = np.meshgrid(ax, ax, indexing="ij")
    A, L = rel(X, Y)
    taken = np.zeros_like(g.road)
    for b in fr["boxes"]:
        taken |= np.hypot(X - b["x"], Y - b["y"]) < max(b["length"], b["width"]) / 2 + 0.5
    grid = {}
    for an, (a0, a1) in (("0-15m", (0, 15)), ("15-30m", (15, 30)), ("30-50m", (30, 50))):
        for ln, (l0, l1) in (("left", (3, 15)), ("centre", (-3, 3)), ("right", (-15, -3))):
            cell = g.road & (A >= a0) & (A < a1) & (L >= l0) & (L < l1)
            grid[f"{an} {ln}"] = {"road_m2": int(cell.sum()), "free_m2": int((cell & ~taken).sum())}
    drive = scenespec.drive_side({}, fr)
    out = {"frame": fid, "group": fr.get("group"), "desc": fr.get("desc", ""), "location": fr.get("location"),
           "has_map": bool(ds.get("map_root") and fr.get("pose")), "drive_side": drive, "road_m2": int(g.road.sum()),
           "objects": objs[:60], "objects_total": len(objs), "road_ahead": grid,
           "zone_cells": {z: int(len(scenespec.cells(z, g, fwd, drive=drive))) for z in scenespec.ZONES},
           "note": "ahead_m > 0 is in front of the ego vehicle; left_m > 0 is to its left; heading_deg is relative to the ego heading."}
    if image:
        QUICK.mkdir(parents=True, exist_ok=True)
        tools.render(ds, fid, fr, QUICK / "frame.png")
        out["image_png"] = base64.b64encode((QUICK / "frame.png").read_bytes()).decode()
    return out


def spec_reference() -> dict:
    return {"reference": scenespec.REFERENCE, "meshes": mesh.names(),
            "scenarios": [{"file": f.name, "spec": json.loads(f.read_text(encoding="utf-8"))} for f in sorted(SCENARIOS.glob("*.json"))]}


def editor_gate(name: str, wx: dict, seed: int):
    """Phép kiểm cuối cho vật mà Đặt tự động và AI Prompter đưa vào editor: chạy đúng phép tính Thử nhanh sẽ vẽ, với thời
    tiết và seed của tài liệu, để vật đã đưa vào thì hiện là hợp lệ (đặt được, không mã E). Trả hàm cho scenespec.Ctx,
    hoặc None khi trời quang: lúc đó scenespec.audit đã là đúng phép tính đó."""
    if wx["model"] == "none":
        return None

    def gate(fid, picks):   # mưa, sương, lỗi cảm biến có thể xoá hết điểm của vật vừa đặt
        pts0, g, scene, boxes, _, _, log, _ = play_compute(name, fid, "manual", wx, 0, seed, None, picks)
        bad = {i: l["why"] or {"occluded": 1} for i, l in enumerate(log) if not l["placed"]}
        obst, left = pts0[g.h > OBST_H[0]], set()
        for i, b in enumerate(boxes):
            if b.get("synthetic"):
                left.add(b["pick"])
                err = [c for c in validate.check_box(b, [o for j, o in enumerate(boxes) if j != i], g, obst, scene, {})[0] if c.startswith("E")]
                if err:
                    bad[b["pick"]] = dict.fromkeys(err, 1)
        bad.update({i: {"E5_empty": 1} for i in range(len(picks)) if i not in left and i not in bad})   # hộp bị bỏ vì hết điểm
        return bad
    return gate


def doc_weather(wx) -> dict:
    """Thời tiết của tài liệu ({model, rate, ...} như giao diện giữ) -> dạng weather_args."""
    wx = wx if isinstance(wx, dict) else {}
    return weather_args({**wx, "weather": wx.get("model", "none")})


def spec_preview(body: dict) -> dict:
    """editor=True (giao diện và ô câu lệnh gửi): kết quả sẽ vào editor, nên vật phải qua editor_gate và phải hợp lệ khi
    đứng cùng các vật đã có trong tài liệu (existing = {id frame: [picks]}). MCP và lô thì không: lô chấm bằng validate."""
    name, spec = body.get("dataset", ""), body.get("spec")
    ds = get_ds(name)
    errors = scenespec.validate_spec(spec, ds)
    if errors:
        return {"errors": errors}
    gate, have = None, {}
    if body.get("editor"):
        gate = editor_gate(name, scenespec.weather_of(spec), int(num(spec, "seed", 42, 0, 10 ** 6)))
        old = body.get("existing") if isinstance(body.get("existing"), dict) else {}
        have = {fid: picks_arg(name, v) for fid, v in old.items() if fid in ds["frames"] and v}
    bank = spec_bank(name, spec, [p for v in have.values() for p in v])
    res = scenespec.preview(spec, ds, bank, int(num(body, "scenes", 3, 1, 10)), gate, have)
    return {"errors": [], **res}


PROMPT = {"busy": False, "log": [], "result": None, "error": None}   # ô câu lệnh: một yêu cầu một lúc, giao diện hỏi tiến độ


def prompt_tool(dataset: str, name: str, inp: dict, existing=None) -> dict:
    """Công cụ cho Claude trong ô câu lệnh: cùng phép tính với MCP, bộ dữ liệu cố định theo lựa chọn của người dùng."""
    if name == "describe_dataset":
        return ds_brief(dataset)
    if name == "spec_reference":
        return spec_reference()
    if name == "find_frames":
        return find_frames(dataset, inp.get("where") or {}, int(num(inp, "length", 1, 1, 40)), int(num(inp, "limit", 10, 1, 50)))
    if name == "describe_frame":
        with COMPUTE:
            return frame_brief(dataset, str(inp.get("frame", "")))
    if name in ("preview_spec", "submit_spec"):
        inp = {**inp, "existing": existing}   # vật đã có trong tài liệu của người dùng, không phải thứ model gửi
        with COMPUTE:
            res = spec_preview({"dataset": dataset, "spec": inp.get("spec"), "scenes": inp.get("scenes", 2 if name == "submit_spec" else 3),
                                "editor": True, "existing": inp.get("existing")})
        if res["errors"]:
            return {"accepted": False, "errors": res["errors"]}
        first = next(iter(res["manual"].items()), None)   # một frame mẫu là đủ để đọc; toàn bộ vị trí thì dài vô ích
        out = {"report": res["report"], "weather": res["weather"], "sample_frame": first and {"frame": first[0], "placements": first[1]}}
        if name == "submit_spec":
            out["accepted"] = bool(res["report"]["scenes"]) or not (inp.get("spec") or {}).get("objects")
            if not out["accepted"]:
                out["why"] = "No scene could be placed; change the spec or explain to the user instead of submitting."
        return out
    raise KeyError(f"không có công cụ {name}")


def ai_cfg() -> dict:
    """Cách đọc câu lệnh người dùng chọn ở Cài đặt > AI. Chưa chọn mà đã có khoá Claude thì dùng Claude như bản trước."""
    saved = read_settings().get("ai")
    if saved:
        return {**prompter.DEFAULT, **saved}
    if os.environ.get("ANTHROPIC_API_KEY"):
        return {**prompter.DEFAULT, "provider": "anthropic", "model": os.environ.get("STUDIO_MODEL", "claude-opus-5-5"),
                "effort": os.environ.get("STUDIO_EFFORT", "medium")}
    return dict(prompter.DEFAULT)


def ai_key(provider: str) -> str:
    """Khoá của nhà cung cấp: khoá đã lưu, không có thì biến môi trường. Không bao giờ gửi về trang."""
    info = prompter.PROVIDERS.get(provider, {})
    if provider == "anthropic":
        return os.environ.get("ANTHROPIC_API_KEY", "")
    return read_settings().get(info.get("key", ""), "") or os.environ.get(info.get("env", ""), "") if info.get("key") else ""


def ai_models(q: dict) -> dict:
    """GET /api/ai/models?provider=&base=: danh sách model đọc từ API của nhà cung cấp (bằng khoá đã lưu)."""
    c = {**ai_cfg(), "provider": q.get("provider", [""])[0], "base": q.get("base", [""])[0].strip()}
    if c["provider"] not in prompter.PROVIDERS:
        raise KeyError("provider")
    check_base(c["base"])
    try:
        return {"models": prompter.models(c, ai_key(c["provider"]))}
    except prompter.AIError as e:
        raise Oops(str(e), e.en) from None


def check_base(url: str):
    if url and not re.fullmatch(r"https?://[\w.\-]+(:\d+)?(/[\w.\-~/]*)?", url):
        raise Oops("Địa chỉ API phải có dạng http(s)://máy[:cổng]/đường-dẫn, ví dụ http://localhost:11434/v1.",
                   "The API address must look like http(s)://host[:port]/path, e.g. http://localhost:11434/v1.")


def run_prompt(body: dict) -> dict:
    """POST /api/prompt: đọc câu lệnh ở luồng nền theo cách đã chọn ở Cài đặt > AI; giao diện hỏi GET /api/prompt để lấy tiến độ."""
    dataset, prompt = str(body.get("dataset", "")), str(body.get("prompt", "")).strip()
    c = ai_cfg()
    key = ai_key(c["provider"])
    if prompter.PROVIDERS.get(c["provider"], {}).get("key") and not key:
        raise Oops("Chưa có khoá API cho nhà cung cấp đã chọn: dán khoá ở Cài đặt > AI, hoặc chọn cách miễn phí.",
                   "No API key for the selected provider: paste one in Settings > AI, or pick a free option.")
    get_ds(dataset)
    if not 3 <= len(prompt) <= 2000:
        raise Oops("Câu lệnh cần 3 đến 2000 ký tự.", "The prompt needs 3 to 2000 characters.")
    if PROMPT["busy"]:
        raise Oops("Đang xử lý một câu lệnh khác.", "Another prompt is still running.")
    existing = body.get("existing")   # vật đã có trong tài liệu: vật AI đặt thêm phải hợp lệ khi đứng cùng chúng
    base = body.get("spec") if isinstance(body.get("spec"), dict) else None   # câu lệnh nối tiếp: sửa bản mô tả đang có, không viết lại từ đầu
    ask = prompt if base is None or c["provider"] == "offline" else (
        f"{prompt}\n\nThis request modifies an existing scene spec. Keep every field the request does not change. "
        f"Current spec:\n{json.dumps(base, ensure_ascii=False)}")
    PROMPT.update(busy=True, log=[], result=None, error=None, error_en=None, prompt=prompt, dataset=dataset, started=time.time())
    note = PROMPT["log"].append   # bước: chuỗi; suy nghĩ của model: {"think": chữ}, giao diện hiện như khung chat

    def think(s):
        if s and s.strip():
            note({"think": s.strip()})

    def check(spec):   # cảnh nhiều frame thì thử 1 cảnh cho nhanh, cảnh tĩnh thử 3
        n = 1 if int(num((spec.get("frames") or {}) if isinstance(spec, dict) else {}, "length", 1, 1, 40)) > 1 else 3
        with COMPUTE:
            return spec_preview({"dataset": dataset, "spec": spec, "scenes": n, "editor": True, "existing": existing})

    def work():
        try:
            note("Đọc bộ dữ liệu")
            brief = ds_brief(dataset)
            if c["provider"] == "anthropic" and c.get("deep"):   # chế độ kỹ: Claude tự dùng công cụ nhiều lượt, chậm hơn
                res = assistant.ask(ask, dataset, lambda n, i: prompt_tool(dataset, n, i, existing), note=note, cfg=c, think=think)
                if res.get("spec") is not None:
                    res["spec"].setdefault("prompt", prompt)
                    note("Dựng cảnh thử")
                    res["preview"] = check(res["spec"])
                res.update(ok=res.get("spec") is not None, provider="anthropic")
            else:
                ref = spec_reference()
                res = prompter.generate(ask, brief, ref["reference"], ref["scenarios"][0]["spec"] if ref["scenarios"] else {},
                                        check, c, key, ref["scenarios"], note, think)
            if isinstance(res.get("spec"), dict):   # giữ lời người dùng (kèm lời trước đó), không giữ đoạn ghép gửi cho model
                res["spec"]["prompt"] = (f"{base.get('prompt', '')} → {prompt}" if base and base.get("prompt") else prompt)[:1000]
            res["seconds"] = round(time.time() - PROMPT["started"], 1)
            PROMPT["result"] = res
        except prompter.AIError as e:
            PROMPT["error"], PROMPT["error_en"] = str(e), e.en
        except Exception as e:   # lỗi mạng, khoá sai, lỗi lạ: báo nguyên văn cho người dùng
            PROMPT["error"] = str(e)
        finally:
            PROMPT["busy"] = False
    threading.Thread(target=work, daemon=True).start()
    return prompt_state()


def prompt_state() -> dict:
    c = ai_cfg()
    return {**PROMPT, "available": True, "provider": c["provider"], "model": c["model"], "effort": c["effort"]}


def write_card(meta: dict, d: Path):
    """dataset_card.md: lô này được tạo từ câu lệnh nào, bản mô tả nào, ra bao nhiêu, giới hạn gì."""
    r, s, spec = meta.get("spec_report", {}), meta.get("summary", {}), meta["spec"]
    lines = [f"# {meta['name']}", "",
             f"- Tạo lúc {meta['created']} bằng LiDAR Scene Studio, từ bộ dữ liệu `{meta['dataset']}`.",
             f"- Yêu cầu gốc: {meta.get('prompt') or '(không ghi)'}",
             f"- Xin {r.get('scenes_requested')} cảnh, được {r.get('scenes')} cảnh, {r.get('frames')} frame.",
             "- Vật chèn (số vật khác nhau mỗi cảnh): " + (", ".join(f"{k} {v}" for k, v in r.get("per_scene", {}).items()) or "không có, lô chỉ áp thời tiết") + ".",
             f"- Thời tiết: {json.dumps(meta['params']['weather'], ensure_ascii=False) if meta['params']['weather']['model'] != 'none' else 'trời quang'}.",
             f"- Frame hợp lệ theo máy chấm (E1–E5): {s.get('valid_extended_txt')}; frame không có vật chèn: {s.get('empty', 0)}.",
             "- Lý do loại khi tìm chỗ đặt: " + (", ".join(f"{k} {v}" for k, v in r.get("rejects", {}).items()) or "không có") + ".",
             *[f"- Ghi chú: {n}" for n in r.get("notes", [])], "",
             "## Giới hạn", "",
             "- Vật chèn là điểm của vật thật cắt từ frame khác, hoặc điểm bắn tia vào mô hình 3D; cảnh nền là frame thật.",
             "- Ảnh camera (nếu có trong gói) là ảnh gốc: vật chèn chỉ có trong point cloud.",
             "- Mưa và sương là mô phỏng suy giảm tín hiệu, chưa kiểm chứng trên dữ liệu thời tiết thật ngoài một ngày mưa.",
             *(["- Nguồn nuScenes: giấy phép CC BY-NC-SA 4.0 (phi thương mại, ghi công, chia sẻ tương tự)."] if "nusc" in meta["dataset"].lower() else []),
             "", "## Bản mô tả cảnh", "", "```json", json.dumps(spec, ensure_ascii=False, indent=1), "```", ""]
    (d / "dataset_card.md").write_text("\n".join(lines))


# ---------------------------------------------------------------- hiển thị point cloud
def pack(pts: np.ndarray, g, syn: list[dict], *, owners=None) -> str:
    """Điểm trong ô ±60 m -> base64 của float32 [x, y, cao hơn mặt đất, số thứ tự vật chèn chứa điểm (0 = không)]."""
    keep = (np.abs(pts[:, :2]).max(1) < VIEW_M) & (np.linalg.norm(pts[:, :3], axis=1) > 1.0)
    p = pts[keep]
    if owners is None:
        owner = np.zeros(len(p), np.float32)
        for i, b in enumerate(syn):
            owner[in_box(p, b)] = i + 1
    else:
        owner = owners[keep]
    out = np.column_stack([p[:, 0], p[:, 1], p[:, 2] - g.z(p[:, 0], p[:, 1]), owner]).astype("<f4")
    return base64.b64encode(out.tobytes()).decode()


def pack_z(pts: np.ndarray) -> str:
    """z thật (hệ cảm biến, mm, int16) của đúng các điểm pack() giữ, cùng thứ tự: để giao diện dựng lại tia quét từ cảm biến."""
    keep = (np.abs(pts[:, :2]).max(1) < VIEW_M) & (np.linalg.norm(pts[:, :3], axis=1) > 1.0)
    return base64.b64encode(np.clip(np.round(pts[keep, 2] * 1000), -32768, 32767).astype("<i2").tobytes()).decode()


def geom(b: dict) -> dict:
    return {a: round(float(b[a]), 3) for a in ("x", "y", "length", "width", "yaw")}


def geom3(b: dict, g) -> dict:
    """geom + chiều cao hộp và độ cao đáy hộp so với mặt đất tại chỗ, cho khung xem 3D."""
    return {**geom(b), "label": b["label"], "height": round(float(b["height"]), 3),
            "pitch": float(b.get("pitch",0.)), "roll": float(b.get("roll",0.)),
            "base": round(float(b["z"] - b["height"] / 2 - g.z(b["x"], b["y"])), 3)}


def blocks(pts: np.ndarray, h: np.ndarray, boxes: list[dict]) -> str:
    """Lưới 120x120 ô 1 m cho khung low poly: chỉ các gờ thấp không có nhãn (con lươn, bó vỉa, rào thấp).
    Giá trị = chiều cao (bội 0,05 m, uint8) của điểm cao nhất trong ô. Bỏ: điểm thuộc hộp đã gán nhãn, ô có điểm
    cao quá 1,5 m (nhà, tường, cây: không dựng), ô dưới 3 điểm (nhiễu), ô xa quá 45 m (mặt đất ước lượng kém)."""
    near = (np.abs(pts[:, :2]).max(1) < VIEW_M) & (np.linalg.norm(pts[:, :2], axis=1) > 2.5)
    keep = near & (h > 0.12)
    for b in boxes:
        keep &= ~in_box(pts, b, 0.3)
    ij = (pts[keep, :2] + VIEW_M).astype(int)
    top, cnt = np.zeros((120, 120), np.float32), np.zeros((120, 120), int)
    np.maximum.at(top, (ij[:, 0], ij[:, 1]), h[keep])
    np.add.at(cnt, (ij[:, 0], ij[:, 1]), 1)
    ax = np.arange(120) + 0.5 - VIEW_M
    ok = (cnt > 2) & (top <= 1.5) & (np.hypot(*np.meshgrid(ax, ax, indexing="ij")) < 45)
    return base64.b64encode(np.where(ok, np.minimum(top * 20, 255), 0).astype(np.uint8).tobytes()).decode()


def road_marks(ds: dict, fr: dict) -> dict:
    """Vạch chia làn, dải phân cách, vạch qua đường từ bản đồ (nếu bộ dữ liệu có)."""
    if not (ds.get("map_root") and fr.get("pose") and fr.get("location")):
        return {}
    return maps.marks(str(_abs(ds, ds["map_root"])), fr["location"], fr["pose"])


def zones(g) -> str:
    return base64.b64encode(np.where(g.road, 1, np.where(g.walk, 2, 0)).astype(np.uint8).tobytes()).decode()


def num(q, key, default, lo, hi):
    try:
        v = q.get(key, default)
        return min(max(float(v[0] if isinstance(v, list) else v), lo), hi)
    except (TypeError, ValueError):
        return default


def weather_args(q) -> dict:
    model = q.get("weather", "none")
    model = model[0] if isinstance(model, list) else model
    if model not in ("none", "naive", "fog", "rain", "snow", "sensor"):
        raise ValueError("weather")
    return {"model": model, "v": num(q, "v", 50, 20, 600), "rate": num(q, "rate", 25, 1, 200),
            "p": num(q, "p", 0.3, 0.05, 0.9), "wet": num(q, "wet", 1, 0, 1), "spray": num(q, "spray", 0, 0, 1),
            "rings": num(q, "rings", 2, 0, 16), "sector": num(q, "sector", 30, 0, 180), "ghosts": num(q, "ghosts", 300, 0, 5000),
            "snow": num(q, "snow", 2, 0.1, 20)}


def labels_arg(name: str, v) -> list[str]:
    """Danh sách lớp do giao diện gửi lên; rỗng = mọi lớp."""
    v = [x for x in ([v] if isinstance(v, str) else list(v or [])) if x]
    if not all(isinstance(x, str) for x in v) or set(v) - {c for c, _ in ds_summary(name)["classes"]}:
        raise Oops("Có lớp không thuộc bộ dữ liệu này.", "Some classes are not in this dataset.")
    return v


GLTF_PREVIEW_CLASSES = set()


def picks_arg(name: str, v) -> list[dict]:
    """Các điểm đặt tay của một scene, toạ độ mét trong hệ cảm biến: [{x, y, label, yaw, free, pose, size, scale, track, contra}].
    free = cảnh tai nạn (bỏ luật vị trí); pose = side | roof (vật lật); size, track = cùng một vật qua nhiều frame."""
    try:
        out = []
        for p in v:
            q = {"x": float(p["x"]), "y": float(p["y"]), "label": str(p.get("label") or ""),
                 "yaw": None if p.get("yaw") is None else float(p["yaw"])}   # yaw: radian, hệ cảm biến
            if p.get("free"):
                q["free"] = True
            if p.get("contra"):
                q["contra"] = True
            if p.get("donor"):
                q["donor"] = str(p["donor"])[:120]   # mã mẫu trong kho: chỉ dùng đúng mẫu này
            if p.get("pose") in ("side", "roof"):
                q["pose"] = p["pose"]
            if p.get("scale") is not None:
                q["scale"] = min(max(float(p["scale"]), 0.5), 2.0)   # mô hình 3D: phóng đều, mỗi vật một cỡ
            if p.get("track") is not None:
                q["track"] = int(p["track"])
            if p.get("size") is not None:
                q["size"] = [min(max(float(x), 0.1), 30.0) for x in p["size"]]
                if len(q["size"]) != 3:
                    raise TypeError
            out.append(q)
    except (TypeError, KeyError, AttributeError, ValueError):
        raise Oops("Vị trí đặt tay sai định dạng.", "Manual placements are malformed.") from None
    if len(out) > MAX_PICKS or not all(math.isfinite(p["x"] + p["y"] + (p["yaw"] or 0)) and max(abs(p["x"]), abs(p["y"])) <= VIEW_M for p in out):
        raise Oops(f"Tối đa {MAX_PICKS} vị trí mỗi scene, mỗi vị trí trong ô ±{VIEW_M:.0f} m.", f"At most {MAX_PICKS} placements per scene, each within ±{VIEW_M:.0f} m.")
    mesh_labels = set(mesh.names()) | GLTF_PREVIEW_CLASSES
    labels_arg(name, [p["label"] for p in out if p["label"] not in mesh_labels])  # lớp mô hình 3D không nằm trong dữ liệu
    return out


def add_mesh(body: dict) -> dict:
    """Nhập một mô hình 3D .obj (mét, trục x = hướng đầu, trục z = lên trên) thành lớp chèn được bằng Đặt tay và bản mô tả."""
    name = re.sub(r"[^a-z0-9_-]", "", str(body.get("name", "")).lower().replace(" ", "_"))[:32]
    if not name:
        raise Oops("Tên mô hình chỉ gồm chữ thường không dấu, số, gạch dưới, gạch nối.", "Model names may only use lowercase letters, digits, underscores and hyphens.")
    taken = {c for n in dataset_names() for c, _ in ds_summary(n)["classes"]}
    if name in {t.lower() for t in taken}:   # trùng tên lớp thật thì mọi lần chèn lớp đó sẽ thành mô hình 3D
        raise Oops(f"'{name}' trùng một lớp có thật trong dữ liệu. Đặt tên khác.", f"'{name}' clashes with a real class in the data. Pick another name.")
    text = mesh.clean_obj(str(body.get("obj", "")))
    mesh.DIR.mkdir(exist_ok=True)
    (mesh.DIR / f"{name}.obj").write_text(text)
    mesh.get.cache_clear()
    V, _ = mesh.get(name)
    return {"name": name, "size": [round(float(v), 2) for v in np.ptp(V, axis=0)], "meshes": mesh.names()}


def place_zone(body: dict) -> dict:
    """Đặt theo vùng: dùng bộ đặt vật của bản mô tả cảnh cho đúng frame đang xem; trả các vị trí đặt tay để người dùng sửa tiếp.
    Vật trả về đã qua editor_gate với thời tiết (weather) và seed của tài liệu, đứng cùng các vật đã có (existing)."""
    name, fid = body.get("dataset", ""), body.get("scene", "")
    ds = get_ds(name)
    if fid not in ds["frames"]:
        raise KeyError("scene")
    o, seed = body.get("object"), int(num(body, "seed", 42, 0, 10 ** 6))   # seed của tài liệu: chấm đúng như Thử nhanh sẽ vẽ
    spec = {"frames": {"scenes": 1}, "objects": [o], "seed": seed}
    errors = scenespec.validate_spec(spec, ds)
    if errors:
        raise Oops(" ".join(errors), "Scene spec errors: " + " ".join(errors))
    spec = scenespec.normalize(spec, ds)
    o = spec["objects"][0]
    if o.get("motion", {}).get("type", "static") != "static":
        raise Oops("Đặt theo vùng chỉ đặt vật đứng yên trên frame đang xem; vật di chuyển thì dùng Quỹ đạo.", "Zone placement only places static objects on this frame; use Trajectory for moving objects.")
    existing = picks_arg(name, body.get("existing") or [])
    ctx, why = scenespec.Ctx(spec, ds, spec_bank(name, spec, existing), editor_gate(name, doc_weather(body.get("weather")), seed)), Counter()
    with scenespec._memo_ground(ctx):   # số vật đã có đổi dãy ô thử, để bấm lần nữa không thử lại đúng các ô cũ
        got = scenespec.place_all(ctx, fid, o, existing, np.random.default_rng([seed, len(existing)]), why,
                                  scenespec.drive_side(spec, ds["frames"][fid]))
    return {"picks": got, "rejects": dict(why)}


def make_trajectory(body: dict) -> dict:
    """Quỹ đạo thẳng đều qua n frame liên tiếp (whole: cả scene; speed: theo vận tốc m/s thay vì tới điểm cuối, xem insert.trajectory):
    trả các điểm đặt tay cho từng frame, chung một mã quỹ đạo và một kích thước hộp."""
    name, fid, label = body.get("dataset", ""), body.get("scene", ""), str(body.get("label") or "")
    ds = get_ds(name)
    if fid not in ds["frames"]:
        raise KeyError("scene")
    try:
        a, b = [float(v) for v in body["a"]][:2], [float(v) for v in body["b"]][:2]
    except (TypeError, KeyError, ValueError):
        raise Oops("Cần điểm đầu và điểm cuối của quỹ đạo.", "A trajectory needs a start and an end point.") from None
    if not all(math.isfinite(v) and abs(v) <= VIEW_M for v in a + b) or len(a + b) != 4:
        raise Oops(f"Điểm đầu và điểm cuối phải nằm trong ô ±{VIEW_M:.0f} m.", f"Start and end must lie within ±{VIEW_M:.0f} m.")
    speed = body.get("speed")
    if speed is not None and not (isinstance(speed, (int, float)) and not isinstance(speed, bool) and 0 < speed <= 60):
        raise Oops("Vận tốc phải lớn hơn 0 và không quá 60 m/s.", "Speed must be above 0 and at most 60 m/s.")
    try:
        pts = insert.trajectory(ds, fid, a, b, int(num(body, "n", 6, 2, 40)), speed, bool(body.get("whole")))
    except ValueError as e:
        raise Oops(str(e), str(e)) from None
    base = picks_arg(name, [{"x": a[0], "y": a[1], "label": label, "free": body.get("free"), "pose": body.get("pose")}])[0]
    base["track"] = int(time.time() * 1000) % 10 ** 9
    if label and label not in mesh.names():  # cùng một vật thì hộp phải như nhau ở mọi frame: lấy kích thước của vật nguồn gần nhất về khoảng cách
        size = scenespec.donor_size(get_bank(name)[0], label, math.hypot(*a))
        if size:
            base["size"] = size
    keep = {k: {**base, **p} for k, p in pts.items() if max(abs(p["x"]), abs(p["y"])) <= VIEW_M}
    ts = [ds["frames"][k].get("ts") for k in pts]
    secs = ts[-1] - ts[0] if len(ts) > 1 and all(v is not None for v in ts) else None
    return {"picks": keep, "frames": len(pts), "outside": len(pts) - len(keep), "seconds": secs,
            "speed": speed if speed is not None else round(math.hypot(b[0] - a[0], b[1] - a[1]) / secs, 2) if secs else None}


def play_compute(name: str, fid: str, mode: str, wx: dict, k: int, seed: int, labels=None, picks=None):
    """Phép tính của Thử nhanh cho một scene, hoàn toàn trong bộ nhớ. Màn Thử nhanh và nút xuất thẳng cùng gọi hàm này
    nên file xuất ra đúng là thứ đang xem. picks đã qua picks_arg. Trả (điểm gốc, mặt đất, điểm sau, hộp, hộp bị bỏ,
    lý do loại, nhật ký đặt tay, tham số thời tiết)."""
    ds = get_ds(name)
    fr = ds["frames"][fid]
    pts0 = read_pts(ds, fr)
    g = ground(ds, fr, pts0, fr["boxes"])
    why, log = Counter(), []
    if mode == "none":
        scene, (boxes, dropped) = pts0, recount(pts0, fr["boxes"])
    elif mode == "manual":
        bank, freq = get_bank(name)
        scene, boxes, dropped = insert.insert_one(ds, fid, bank, freq, "p1", 0, seed, why=why, picks=picks or [], log=log)
    else:
        bank, freq = get_bank(name)
        scene, boxes, dropped = insert.insert_one(ds, fid, bank, freq, mode, k, seed, why=why, labels=labels)
    params, wx = None, dict(wx)
    if wx["model"] != "none":
        scene, params = weather.simulate(scene, boxes, wx.pop("model"), np.random.default_rng(seed), **wx)
        boxes, lost = recount(scene, boxes)
        dropped = dropped + lost
    return pts0, g, scene, boxes, dropped, why, log, params


_PLAY: dict = {}   # kết quả Thử nhanh gần đây: trang scene và 6 ảnh camera hỏi cùng một scene, khỏi tính lại 7 lần


def play_memo(*args, fresh=False):
    """play_compute có nhớ (8 scene gần nhất, gọi trong khoá COMPUTE). Khoá gồm cả thời điểm sửa bộ dữ liệu và danh sách
    mẫu đã loại, để sửa dữ liệu thì tính lại. Người gọi chỉ đọc kết quả, không sửa.
    fresh=True (play): luôn gọi play_compute rồi mới lưu, vì p1_p2/p1p2.py thay app.play_compute để bắt kết quả P1 của
    từng lần Thử nhanh; trả bản nhớ ở đây thì P1–P2 báo "Original P1 compute not captured". Ảnh camera thì đọc bản nhớ."""
    ex = exclude_path(args[0])
    key = json.dumps([args, ds_path(args[0]).stat().st_mtime_ns, ex.stat().st_mtime_ns if ex.is_file() else 0], default=str)
    if fresh or key not in _PLAY:
        _PLAY.pop(key, None)
        _PLAY[key] = play_compute(*args)
        while len(_PLAY) > 8:
            _PLAY.pop(next(iter(_PLAY)))
    return _PLAY[key]


def play_args(q: dict) -> tuple:
    """Tham số của Thử nhanh từ query, đúng thứ tự đối số của play_compute."""
    name, fid, mode = q.get("dataset", [""])[0], q.get("scene", [""])[0], q.get("mode", ["p1"])[0]
    if fid not in get_ds(name)["frames"] or mode not in ("none", "b0", "p1", "manual"):
        raise KeyError("scene/mode")
    picks = picks_arg(name, json.loads(q.get("picks", ["[]"])[0])) if mode == "manual" else None
    labels = labels_arg(name, q.get("labels")) if mode in ("b0", "p1") else None
    return name, fid, mode, weather_args(q), int(num(q, "k", 3, 1, 6)), int(num(q, "seed", 42, 0, 10 ** 6)), labels, picks


def frame_cams(fr: dict) -> dict:
    """Camera có thông số chiếu và có file ảnh trên máy: {tên: {path, K, R, t}}."""
    return {k: c for k, c in (fr.get("cams") or {}).items() if isinstance(c, dict) and Path(c["path"]).is_file()}


def cam_order(cams: dict, boxes: list[dict]) -> list[str]:
    """Tên camera: camera thấy nhiều tâm vật chèn nhất lên đầu, còn lại theo thứ tự trước-trái … sau-phải."""
    c0 = np.array([[b["x"], b["y"], b["z"]] for b in boxes if b.get("synthetic")]).reshape(-1, 3)

    def seen(c):
        K, q = np.array(c["K"]), c0 @ np.array(c["R"]).T + c["t"]
        u = (q @ K.T)[:, :2] / np.maximum(q[:, 2:], 1e-6)
        # ponytail: khổ ảnh suy từ tâm quang học (≈ giữa ảnh) để khỏi mở file ảnh
        return int(((q[:, 2] > 1) & (u >= 0).all(1) & (u < 2 * K[[0, 1], 2]).all(1)).sum())
    return sorted(cams, key=lambda k: (-seen(cams[k]), tools.CAM_ORDER.index(k) if k in tools.CAM_ORDER else 99, k))


def cam_jpeg(cams: dict, q: dict, boxes: list[dict], pts, occ) -> bytes:
    """Ảnh camera q["cam"] có vật chiếu lên; q["show"] = "box", "shape" hoặc "box,shape" (xem cvatio.project_boxes)."""
    c = cams.get(q.get("cam", [""])[0])
    if not c:
        raise KeyError("Scene này không có ảnh camera đó trên máy.")
    show = tuple(s for s in q.get("show", ["box,shape"])[0].split(",") if s in ("box", "shape"))
    return tools.project_boxes(c["path"], c, boxes, show, pts, occ)


CAM_CODE = ("tools.py", "insert.py", "core.py", "weather.py", "mesh.py")   # mã quyết định ảnh vẽ ra: sửa thì vẽ lại
CAM_KEEP = 3000   # ponytail: số ảnh Thử nhanh giữ trên đĩa (~200 KB/ảnh, ≈ 600 MB); vượt thì xoá ảnh cũ nhất


def cam_cached(folder: Path, parts: list, make) -> bytes:
    """Ảnh camera đã vẽ, lưu ở folder/<khoá>.jpg: mở lại scene thì đọc file thay vì chiếu lại.
    Khoá gồm mọi thứ quyết định ảnh (tham số, thời điểm sửa dữ liệu, mã vẽ), nên không bao giờ trả ảnh cũ."""
    code = b"".join((ROOT / f).read_bytes() for f in CAM_CODE if (ROOT / f).is_file()) or support.VERSION.encode()
    f = folder / (hashlib.sha256(json.dumps(parts, default=str).encode() + code).hexdigest()[:24] + ".jpg")
    if f.is_file():
        return f.read_bytes()
    jpg = make()
    folder.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_bytes(jpg)
    tmp.replace(f)   # ghi xong mới đổi tên: không để lại ảnh dở
    return jpg


def play_camera(q: dict) -> bytes:
    """Ảnh camera của Thử nhanh: tính lại đúng scene đang xem (cùng seed thì cùng kết quả). Lưu ở data/camcache/."""
    args = play_args(q)
    ex = exclude_path(args[0])
    parts = [args, q.get("cam"), q.get("show"), ds_path(args[0]).stat().st_mtime_ns, ex.stat().st_mtime_ns if ex.is_file() else 0]

    def make():
        pts0, g, scene, boxes = play_memo(*args)[:4]
        return cam_jpeg(frame_cams(get_ds(args[0])["frames"][args[1]]), q, boxes, scene, pts0[g.h > OBST_H[0]])
    folder = DATA / "camcache"
    jpg = cam_cached(folder, parts, make)
    files = list(folder.glob("*.jpg"))
    if len(files) > CAM_KEEP:
        for old in sorted(files, key=lambda p: p.stat().st_mtime)[:len(files) - CAM_KEEP + 300]:
            old.unlink(missing_ok=True)
    return jpg


def play(q: dict) -> dict:
    """Thử nhanh một scene, hoàn toàn trong bộ nhớ."""
    args = play_args(q)
    t0 = time.perf_counter()
    ds = get_ds(args[0])
    fr = ds["frames"][args[1]]
    pts0, g, scene, boxes, dropped, why, log, params = play_memo(*args, fresh=True)
    obst = pts0[g.h > OBST_H[0]]
    rows = []
    for i, b in enumerate(boxes):
        row = {**geom3(b, g), "label": b["label"], "syn": bool(b.get("synthetic")), "n": b["n_pts"], "dist": round(rng_m(b), 1)}
        if row["syn"]:  # đúng phép kiểm của validate.py: mặt đất và vật cản lấy từ scene GỐC
            row["codes"], _ = validate.check_box(b, [o for j, o in enumerate(boxes) if j != i], g, obst, scene, {})
            row["pick"], row["dr"], row["spin"] = b.get("pick"), b.get("dr"), b.get("spin")
            row["free"], row["pose"], row["mesh"] = b.get("free"), b.get("pose"), b.get("mesh")
            row["donor"] = None if b.get("mesh") else b.get("donor")   # mã mẫu nguồn trong kho, cho nút "Xem mẫu nguồn"
            row["z"] = round(float(b["z"]), 3)   # tâm hộp theo hệ cảm biến, cho phép kiểm tia quét
        rows.append(row)
    return {"before": pack(pts0, g, []), "after": pack(scene, g, [b for b in boxes if b.get("synthetic")]),
            "z": [pack_z(pts0), pack_z(scene)], "sensor_h": round(float(-g.z(0.0, 0.0)), 3),   # tia quét: z thật của điểm, cảm biến cao hơn mặt đất bao nhiêu
            "boxes": rows, "real_before": [geom3(b, g) for b in fr["boxes"]],
            "dropped": [{**geom3(b, g), "syn": bool(b.get("synthetic"))} for b in dropped], "picks": log,
            # lưới 1 m, ô [x + 60, y + 60]: 1 = xe đặt được, 2 = chỉ người đi bộ đặt được (để tô nền khi đặt tay)
            "blocks": blocks(pts0, np.asarray(g.h), fr["boxes"]), "marks": road_marks(ds, fr),
            "zones": zones(g), "cams": cam_order(frame_cams(fr), boxes),
            "stats": {"points_before": len(pts0), "points_after": len(scene), "rejects": dict(why),
                      "ms": round(1000 * (time.perf_counter() - t0)), "weather": params, "desc": fr.get("desc", "")}}


# ---------------------------------------------------------------- lô
def run_dir(rid: str) -> Path:
    if not RUN_ID.match(rid) or not (RUNS / rid / "meta.json").exists():
        raise Oops(f"Không có lô “{rid}”.", f"Batch “{rid}” not found.")
    return RUNS / rid


def read_meta(rid: str) -> dict:
    return json.loads((run_dir(rid) / "meta.json").read_text(encoding="utf-8"))


def write_meta(meta: dict):
    (RUNS / meta["id"] / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))


def list_runs() -> list[dict]:
    out = []
    for p in sorted(RUNS.glob("*/meta.json"), reverse=True):
        m = json.loads(p.read_text(encoding="utf-8"))
        if m["status"] == "running" and JOB["id"] != m["id"]:  # server bị tắt giữa chừng
            m.update(status="error", error="Bị ngắt giữa chừng (server đã tắt).", error_en="Interrupted (the server was closed).")
        out.append(m)
    return out


def start_run(body: dict) -> dict:
    if JOB["id"]:
        raise Oops("Đang có một lô chạy dở, chờ xong rồi tạo lô mới.", "A batch is already running; wait for it to finish.")
    name, mode = body.get("dataset", ""), body.get("mode", "p1")
    ds = get_ds(name)
    if mode not in ("b0", "p1"):
        raise ValueError("mode")
    n_real = sum(f.get("source", "real") == "real" for f in ds["frames"].values())
    targets = int(num(body, "targets", 30, 1, 10 ** 6))
    manual = body.get("manual") or None   # {id scene: [{x, y, label}]}: lô đặt tay, chỉ gồm các scene này
    spec = body.get("spec")               # bản mô tả cảnh (scenespec.py): job() biên dịch nó thành manual
    if spec is not None:
        errors = scenespec.validate_spec(spec, ds)
        if errors:
            raise Oops("Bản mô tả cảnh có lỗi: " + " ".join(errors), "The scene spec has errors: " + " ".join(errors))
        fs = spec.get("frames", {})
        manual, mode, targets = None, "p1", int(fs.get("scenes", 30)) * int(fs.get("length", 1))
    if manual is not None:
        if not isinstance(manual, dict) or len(manual) > 500 or set(manual) - set(ds["frames"]):
            raise Oops("Danh sách scene đặt tay không khớp bộ dữ liệu đang chọn.", "The manual scene list does not match the selected dataset.")
        manual = {fid: picks_arg(name, v) for fid, v in sorted(manual.items())}
        mode, targets = "p1", len(manual)
    rid = time.strftime("%m%d-%H%M%S") + "-" + mode
    meta = {"id": rid, "name": str(body.get("name") or (spec or {}).get("name") or rid)[:60], "dataset": name, "status": "running",
            "created": time.strftime("%Y-%m-%d %H:%M"), "has_map": bool(ds.get("map_root")),
            "params": {"mode": mode, "k": int(num(body, "k", 3, 1, 6)), "seed": int(num(body, "seed", 42, 0, 10 ** 6)),
                       "balance": bool(body.get("balance")), "targets": min(targets, n_real),
                       "labels": [] if manual or spec is not None else labels_arg(name, body.get("labels")), "manual": manual,
                       "traps": bool(body.get("traps")) and not manual and spec is None,
                       "weather": scenespec.weather_of(spec) if spec is not None else weather_args(body)}}
    if spec is not None:
        meta.update(spec=spec, prompt=str(spec.get("prompt") or "")[:1000])
    (RUNS / rid).mkdir(parents=True)
    write_meta(meta)
    JOB.update(id=rid, stage="Dựng kho vật thể", done=0, total=0)
    threading.Thread(target=job, args=(meta,), daemon=True).start()
    return meta


def job(meta: dict):
    d, p = RUNS / meta["id"], meta["params"]
    wx = dict(p["weather"])
    model = wx.pop("model")

    def tick():
        if JOB["cancel"]:   # nút Huỷ: dừng ở scene kế tiếp, lô ghi trạng thái lỗi "đã huỷ"
            raise Oops("Đã huỷ lô theo yêu cầu.", "Batch cancelled by the user.")
        JOB["done"] += 1

    try:
        ds = get_ds(meta["dataset"])
        t0 = time.perf_counter()
        if meta.get("spec"):   # bản mô tả cảnh -> vị trí đặt tay; từ đây lô đi đúng đường của lô đặt tay
            JOB.update(stage="Biên dịch bản mô tả cảnh: chọn frame, tìm chỗ đặt", total=p["targets"])
            res = scenespec.compile_spec(meta["spec"], ds, spec_bank(meta["dataset"], meta["spec"]), tick)
            meta["spec_report"] = res["report"]
            if not res["manual"]:
                why = " ".join(res["report"]["notes"]), json.dumps(res["report"]["rejects"], ensure_ascii=False)
                raise Oops(f"Không cảnh nào đặt được theo bản mô tả. {why[0]} Lý do loại: {why[1]}",
                           f"No scene could be placed from the spec. {why[0]} Rejects: {why[1]}")
            p["manual"] = {fid: picks_arg(meta["dataset"], v) for fid, v in res["manual"].items()}
            p["targets"] = len(p["manual"])
            JOB["done"] = 0
        JOB["total"] = p["targets"] * (3 if model != "none" else 2)
        JOB["stage"] = "Chèn vật thể (dựng kho vật trước, có thể mất 15 giây)"
        if p.get("manual") is not None:  # đặt tay: dùng đúng kho vật của màn Thử nhanh để lô khớp với bản xem trước
            with COMPUTE:
                bank = spec_bank(meta["dataset"], meta["spec"]) if meta.get("spec") else get_bank(meta["dataset"])[0]
            kw = {"targets": list(p["manual"]), "picks": p["manual"], "bank": bank}
        else:
            kw = {"targets": p["targets"], "labels": p.get("labels")}
        meta["insert"] = insert.run(ds, d / "ins", p["mode"], p["k"], p["seed"], balance=p["balance"], tick=tick, **kw)
        final = d / "ins" / "dataset.json"
        if model != "none":
            JOB["stage"] = "Áp thời tiết"
            meta["weather_stats"] = weather.apply(load_ds(final), d / "wx", p["seed"], tick, model=model, **wx)
            final = d / "wx" / "dataset.json"
        JOB["stage"] = "Chấm scene hợp lệ"
        fds = load_ds(final)
        rows, scenes = validate.check(fds, tick=tick)
        validate.write_rows(rows, d / "checks.csv")
        meta["summary"] = validate.summarize(rows, scenes, allow_empty=bool(meta.get("spec")))
        review = final
        if p["traps"]:
            JOB["stage"] = "Trộn scene bẫy cho người duyệt"
            validate.make_traps(fds, d / "traps", p["seed"])
            review = d / "traps" / "dataset.json"
            rows, _ = validate.check(load_ds(review))
        validate.write_rows(rows, d / "review_checks.csv")
        JOB["stage"] = "Thống kê cân bằng lớp"
        brows, before, after = tools.balance(ds, load_ds(d / "ins" / "dataset.json"), d / "balance")
        meta["balance"] = {"rows": [{k: r[k] for k in ("class", "real", "inserted", "after")} for r in brows],
                           "imbalance": [round(before, 1), round(after, 1)]}
        meta.update(status="done", final=str(final.relative_to(d)), review=str(review.relative_to(d)),
                    seconds=round(time.perf_counter() - t0, 1))
        if meta.get("spec"):
            write_card(meta, d)
    except Oops as e:   # lỗi của lô phải hiện lên giao diện, không được nuốt
        meta.update(status="error", error=str(e), error_en=e.en)
        if not JOB["cancel"]:   # tự bấm Huỷ thì không phải lỗi
            support.log_error("server", "run.job", e.en, level="user")
    except Exception as e:
        meta.update(status="error", error=f"{type(e).__name__}: {e}", error_en=f"{type(e).__name__}: {e}")
        traceback.print_exc()
        support.log_exception("server", "run.job", e)
    finally:
        write_meta(meta)
        JOB.update(id=None, stage="", done=0, total=0, cancel=False)


def review_rows(d: Path) -> list[dict]:
    f = d / "reviews.csv"
    return list(csv.DictReader(f.open(encoding="utf-8-sig"))) if f.exists() else []


def run_detail(rid: str) -> dict:
    meta, d = read_meta(rid), run_dir(rid)
    human = []
    if meta["status"] == "done":
        answer = d / "traps" / "MANIFEST.csv"
        for who in sorted({r["reviewer"] for r in review_rows(d)}):
            human.append({"reviewer": who, **tools.score(d / "reviews.csv", d / "review_checks.csv",
                                                         answer if answer.exists() else None, who)})
    meta["human"] = human
    meta["files"] = sorted(f for f in FILES if (d / f).exists())
    return meta


def review_ds(rid: str):
    d = run_dir(rid)
    path = d / read_meta(rid)["review"]
    return d, cached(("rds", rid), path, lambda: load_ds(path))


def scene_list(rid: str, reviewer: str) -> dict:
    d, ds = review_ds(rid)
    ids = sorted(ds["frames"])
    np.random.default_rng(read_meta(rid)["params"]["seed"]).shuffle(ids)  # thứ tự cố định, trộn lẫn scene bẫy
    done = {r["scene"]: r for r in review_rows(d) if r["reviewer"] == reviewer}
    return {"scenes": [{"id": s, "review": done.get(s)} for s in ids]}


def scene_base(rid: str, sid: str):
    """Scene của lô để duyệt: (thư mục lô, bộ duyệt, frame, điểm sau, điểm trước, hộp thật, mặt đất của scene trước)."""
    d, ds = review_ds(rid)
    fr = ds["frames"][sid]
    after, before = read_pts(ds, fr), read_pts(ds, fr, "parent_bin")
    real = [b for b in fr["boxes"] if not b.get("synthetic")]
    return d, ds, fr, after, before, real, ground(ds, fr, before, real, parent=True)


def review_cams(rid: str, sid: str) -> dict:
    """Ảnh camera của khung hình gốc mà scene sid dựng từ đó (xem context_images)."""
    try:
        src = get_ds(read_meta(rid)["dataset"])
    except (KeyError, FileNotFoundError):  # bộ dữ liệu gốc không còn trên máy: vẫn duyệt được, chỉ không có ảnh
        return {}
    return frame_cams(src["frames"].get(sid.split("__")[0], {}))


def scene_camera(rid: str, q: dict) -> bytes:
    """Ảnh camera của scene trong lô. Lưu ở runs/<lô>/camcache/: xoá lô là xoá luôn ảnh."""
    sid = q.get("sid", [""])[0]
    d = run_dir(rid)

    def make():
        _, _, fr, after, before, _, g = scene_base(rid, sid)
        return cam_jpeg(review_cams(rid, sid), q, fr["boxes"], after, before[g.h > OBST_H[0]])
    return cam_cached(d / "camcache", [sid, q.get("cam"), q.get("show"), (d / read_meta(rid)["review"]).stat().st_mtime_ns], make)


def scene_view(rid: str, sid: str, blind: bool) -> dict:
    d, ds, fr, after, before, real, g = scene_base(rid, sid)
    codes = cached(("codes", rid), d / "review_checks.csv", lambda: {
        (r["scene"], int(r["idx"])): r["codes"].split() for r in csv.DictReader((d / "review_checks.csv").open())})
    rows = []
    for i, b in enumerate(fr["boxes"]):
        row = {**geom3(b, g), "label": b["label"], "syn": bool(b.get("synthetic")),
               "n": int(in_box(after, b).sum()), "dist": round(rng_m(b), 1)}
        if row["syn"]:  # duyệt mù: không gửi mã lỗi của checker; không bao giờ gửi scene nào là bẫy
            row["codes"] = None if blind else codes.get((sid, i), [])
        rows.append(row)
    gone = [b for b in fr.get("dropped", []) if not b.get("synthetic")]
    return {"before": pack(before, g, []), "after": pack(after, g, [b for b in fr["boxes"] if b.get("synthetic")]),
            "boxes": rows, "real_before": [geom3(b, g) for b in real + gone],
            "dropped": [{**geom3(b, g), "syn": bool(b.get("synthetic"))} for b in fr.get("dropped", [])],
            "blocks": blocks(before, np.asarray(g.h), real + gone), "marks": road_marks(ds, fr), "zones": zones(g), "weather": fr.get("weather"),
            "cams": cam_order(review_cams(rid, sid), fr["boxes"])}


def save_review(rid: str, body: dict) -> dict:
    d, ds = review_ds(rid)
    who, sid, verdict = str(body.get("reviewer", "")).strip()[:40], body.get("scene"), body.get("verdict")
    if not who or sid not in ds["frames"] or verdict not in ("hop_le", "khong_hop_le", "khong_chac"):
        raise ValueError("review")
    row = {"reviewer": who, "scene": sid, "verdict": verdict,
           "reasons": " ".join(r for r in body.get("reasons", []) if re.fullmatch(r"[a-z_]+", str(r))),
           "seconds": round(num(body, "seconds", 0, 0, 3600), 1), "note": str(body.get("note", ""))[:300]}
    rows = [r for r in review_rows(d) if (r["reviewer"], r["scene"]) != (who, sid)] + [row]
    with (d / "reviews.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, REVIEW_FIELDS)
        w.writeheader()
        w.writerows(rows)
    return {"saved": True}


def context_images(meta: dict, ds: dict) -> dict:
    """Ảnh camera của khung hình gốc cho từng frame của lô: {id frame: {tên camera: {path, K, R, t}}}.
    Ảnh là ảnh thật: vật chèn chỉ có trong point cloud; tools.cvat ghi kèm thông số camera để CVAT tự chiếu cuboid lên ảnh."""
    src, out = get_ds(meta["dataset"]), {}
    for fid in ds["frames"]:
        # ponytail: id frame dẫn xuất luôn là "<id gốc>__<hậu tố>"; nếu đổi cách đặt tên thì dò theo trường parent
        cams = src["frames"].get(fid.split("__")[0], {}).get("cams") or {}
        cams = {k: c for k, c in cams.items() if Path(c["path"] if isinstance(c, dict) else c).is_file()}
        if cams:
            out[fid] = cams
    return out


def cvat_mode() -> str:
    return "online" if read_settings().get("cvat_mode") == "online" else "local"


def cvat_request(base: str, method: str, path: str, headers: dict, data: bytes | None = None, timeout: int = 600) -> dict:
    """Một lời gọi REST tới CVAT. CVAT trên máy: không bao giờ qua proxy để cookie chỉ tới đúng máy này."""
    req = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({})) if CVAT_OK.fullmatch(base) else urllib.request.build_opener()
    with opener.open(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


def cvat_call(auth: dict, method: str, path: str, fields: dict | None = None, upload: tuple | None = None) -> dict:
    """Lời gọi REST bằng phiên đã có: cookie của CVAT trên máy (không dùng mật khẩu), hoặc token của CVAT online.

    fields: JSON, hoặc các trường form nếu có upload = (tên trường, tên file, bytes).
    """
    headers, data = dict(auth["headers"]), None
    if upload:
        bnd, (name, filename, blob) = secrets.token_hex(16), upload
        parts = [f'--{bnd}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in (fields or {}).items()]
        parts.append(f'--{bnd}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                     f'Content-Type: application/zip\r\n\r\n'.encode() + blob + b"\r\n")
        data = b"".join(parts) + f"--{bnd}--\r\n".encode()
        headers["Content-Type"] = f"multipart/form-data; boundary={bnd}"
    elif fields is not None:
        data, headers["Content-Type"] = json.dumps(fields).encode(), "application/json"
    base = auth["base"]
    try:
        return cvat_request(base, method, path, headers, data)
    except urllib.error.HTTPError as e:
        body = e.read(300).decode(errors="replace")
        if e.code in (401, 403):
            raise Oops(f"CVAT từ chối phiên đăng nhập ({e.code}: {body[:200]}). Đăng nhập lại (nút CVAT ở thanh trên) rồi thử lại.",
                       f"CVAT rejected the session ({e.code}: {body[:200]}). Log in again.") from None
        raise Oops(f"CVAT báo lỗi {e.code} ở {path.split('?')[0]}: {body}", f"CVAT returned HTTP {e.code} on {path.split('?')[0]}: {body}") from None
    except (urllib.error.URLError, OSError):
        raise Oops(f"Không kết nối được CVAT ở {base}. Bật CVAT rồi thử lại (nút CVAT ở thanh trên).",
                   f"Cannot connect to CVAT at {base}.") from None


def cvat_wait(auth: dict, rq: dict, what: tuple[str, str]):
    """Chờ một việc nền của CVAT. what = (tên việc tiếng Việt, tiếng Anh)."""
    if not rq.get("rq_id"):
        raise Oops(f"CVAT không trả mã theo dõi cho bước {what[0]}.", f"CVAT returned no request id for step: {what[1]}.")
    for _ in range(900):
        r = cvat_call(auth, "GET", f"/api/requests/{quote(str(rq['rq_id']), safe='')}")
        if r.get("status") == "finished":
            return
        if r.get("status") == "failed":
            msg = str(r.get("message", ""))[:300]
            raise Oops(f"CVAT không {what[0]} được: {msg}", f"CVAT failed to {what[1]}: {msg}")
        time.sleep(1)
    raise Oops(f"CVAT {what[0]} quá 15 phút chưa xong.", f"CVAT step '{what[1]}' did not finish in 15 minutes.")


def cvat_cookie_auth(cookie_header: str | None) -> dict | None:
    """Phiên của CVAT trên máy lấy từ cookie (cùng máy, cùng tên localhost, cookie không phân biệt cổng). None nếu chưa đăng nhập."""
    c = SimpleCookie(cookie_header or "")
    auth = {"sessionid": c["sessionid"].value if "sessionid" in c else "",
            # CSRF của Django chỉ so cookie với header, nên chưa có cookie thì tự sinh một cặp khớp nhau
            "csrftoken": c["csrftoken"].value if "csrftoken" in c else secrets.token_hex(16)}
    if not all(re.fullmatch(r"[A-Za-z0-9]{8,128}", v) for v in auth.values()):
        return None
    return {"base": CVAT, "headers": {"Cookie": f"sessionid={auth['sessionid']}; csrftoken={auth['csrftoken']}", "X-CSRFToken": auth["csrftoken"]}}


def cvat_auth(cookie_header: str | None) -> dict:
    """Phiên dùng để đẩy task theo chế độ đang chọn ở Cài đặt; gọi thử một lần để biết sớm CVAT có chạy và phiên còn hạn không."""
    if cvat_mode() == "online":
        s = read_settings()
        if not s.get("cvat_token"):
            raise Oops("Chưa đăng nhập CVAT online. Bấm nút CVAT ở thanh trên rồi đăng nhập.", "Not logged in to CVAT online.")
        auth = {"base": s.get("cvat_online") or "https://app.cvat.ai", "headers": {"Authorization": f"Token {s['cvat_token']}"}}
    else:
        auth = cvat_cookie_auth(cookie_header)
        if auth is None:
            raise Oops(f"Chưa đăng nhập CVAT trên máy. Bấm nút CVAT ở thanh trên, mở CVAT và đăng nhập (trình duyệt: mở Studio bằng "
                       f"http://localhost:{PORT}, không dùng 127.0.0.1).", f"No CVAT session found for {CVAT}. Log in to local CVAT first.")
    cvat_call(auth, "GET", "/api/users/self")
    return auth


def cvat_upload(auth: dict, name: str, labels: list[str], d: Path) -> int:
    """Tạo task 3D trong CVAT từ d/task.zip và d/annotations.zip; trả mã task."""
    if not labels:
        raise Oops("Không có cuboid nào nên chưa tạo được task CVAT (task cần ít nhất một nhãn).",
                    "No cuboids, so no CVAT task was created (a task needs at least one label).")
    task = cvat_call(auth, "POST", "/api/tasks", {"name": name[:200],
                                                  "labels": [{"name": x, "type": "cuboid", "attributes": [tools.CVAT_ORIGIN]} for x in labels]})
    try:  # ponytail: đọc cả zip vào RAM; lô vài trăm scene (hàng trăm MB) thì chuyển sang upload TUS của CVAT
        cvat_wait(auth, cvat_call(auth, "POST", f"/api/tasks/{task['id']}/data", {"image_quality": 70},
                                  ("client_files[0]", "task.zip", (d / "task.zip").read_bytes())), ("tạo task", "create the task"))
        cvat_wait(auth, cvat_call(auth, "POST", f"/api/tasks/{task['id']}/annotations?format={quote('Datumaro 3D 1.0')}", {},
                                  ("annotation_file", "annotations.zip", (d / "annotations.zip").read_bytes())), ("nạp cuboid", "load cuboids"))
    except Oops as e:
        raise Oops(f"{e} Task #{task['id']} đã tạo dở trong CVAT; xoá nó ở đó trước khi thử lại.",
                   f"{e.en} Task #{task['id']} was left half-created in CVAT; delete it there before retrying.") from None
    return task["id"]


def cvat_status(cookie_header: str | None) -> dict:
    """Màn CVAT: chế độ đang dùng; với CVAT trên máy thì Docker có chạy, container CVAT, server trả lời chưa, đã đăng nhập chưa."""
    s = read_settings()
    local = {"url": CVAT, "docker": support.docker_state(), "reachable": False, "version": "", "user": "", "install": support.INSTALL}
    try:
        local["version"] = str(cvat_request(CVAT, "GET", "/api/server/about", {}, timeout=4).get("version", ""))
        local["reachable"] = True
        auth = cvat_cookie_auth(cookie_header)
        if auth:
            local["user"] = str(cvat_request(CVAT, "GET", "/api/users/self", auth["headers"], timeout=4).get("username", ""))
    except (urllib.error.URLError, OSError, ValueError):
        pass
    online = {"url": s.get("cvat_online") or "https://app.cvat.ai", "user": s.get("cvat_user", "") if s.get("cvat_token") else ""}
    return {"mode": cvat_mode(), "local": local, "online": online}


def cvat_login(body: dict) -> dict:
    """Đăng nhập CVAT online bằng tài khoản CVAT; chỉ lưu token CVAT trả về, không lưu mật khẩu."""
    url = str(body.get("url") or "https://app.cvat.ai").strip().rstrip("/")
    user, pw = str(body.get("username", "")).strip(), str(body.get("password", ""))
    if not CVAT_ONLINE.fullmatch(url):
        raise Oops("Địa chỉ CVAT online phải bắt đầu bằng https://, ví dụ https://app.cvat.ai.", "The CVAT online address must start with https://.")
    if not user or not pw:
        raise Oops("Nhập tên đăng nhập và mật khẩu CVAT.", "Enter your CVAT username and password.")
    try:
        key = cvat_request(url, "POST", "/api/auth/login", {"Content-Type": "application/json"},
                           json.dumps({"username": user, "password": pw}).encode(), timeout=20).get("key")
    except urllib.error.HTTPError as e:
        if e.code == 400:
            raise Oops("CVAT không nhận tên đăng nhập hoặc mật khẩu này. Tài khoản đăng nhập bằng Google/GitHub cần đặt mật khẩu trong CVAT trước.",
                       "CVAT rejected these credentials.") from None
        raise Oops(f"CVAT báo lỗi {e.code} khi đăng nhập.", f"CVAT returned HTTP {e.code} on login.") from None
    except (urllib.error.URLError, OSError):
        raise Oops(f"Không kết nối được {url}. Kiểm tra mạng.", f"Cannot connect to {url}.") from None
    if not key:
        raise Oops("CVAT không trả token đăng nhập.", "CVAT returned no login token.")
    s = read_settings()
    s.update(cvat_mode="online", cvat_online=url, cvat_user=user, cvat_token=key)
    write_settings(s)
    return cvat_status(None)


def cvat_settings(body: dict, cookie_header: str | None) -> dict:
    """Đổi chế độ (local | online) hoặc đăng xuất CVAT online."""
    s = read_settings()
    if body.get("mode") in ("local", "online"):
        s["cvat_mode"] = body["mode"]
    if body.get("logout"):
        s.pop("cvat_token", None)
    write_settings(s)
    return cvat_status(cookie_header)


CVAT_HINT = ("Chỉ xem vật chèn: trong CVAT mở Filters, chọn thuộc tính origin == synthetic.",
             "To see only inserted objects: in CVAT open Filters and pick attribute origin == synthetic.")


def cvat_push(rid: str, cookie_header: str | None) -> dict:
    """Tạo task 3D trong CVAT từ lô đã xong: point cloud + mọi cuboid (thật và chèn)."""
    meta, d = read_meta(rid), run_dir(rid)
    if meta["status"] != "done":
        raise Oops("Lô chưa chạy xong.", "The batch has not finished.")
    auth = cvat_auth(cookie_header)
    ds = load_ds(d / meta["final"])
    images = context_images(meta, ds)
    n, m = tools.cvat(ds, d / "cvat", images=images)
    n_img = sum(len(v) for v in images.values())
    labels = sorted({b["label"] for f in ds["frames"].values() for b in f["boxes"]})
    tid = cvat_upload(auth, f"Labelking · {meta['name']}", labels, d / "cvat")
    meta["cvat"] = {"task": tid, "url": f"{auth['base']}/tasks/{tid}", "frames": n, "cuboids": m}
    write_meta(meta)
    return {"message": L(f"Đã tạo task #{tid} trong CVAT: {n} khung hình, {m} cuboid, {n_img} ảnh camera. {CVAT_HINT[0]}",
                         f"Created CVAT task #{tid}: {n} frames, {m} cuboids, {n_img} camera images. {CVAT_HINT[1]}"),
            "url": meta["cvat"]["url"], "files": ["cvat/task.zip", "cvat/annotations.zip"]}


def quick_export(body: dict, cookie_header: str | None) -> dict:
    """Xuất thẳng từ Thử nhanh, không tạo lô. kind = cvat (ghi hai file zip) | cvat_push (tạo luôn task trong CVAT trên máy).
    Phạm vi: scene đang xem với đúng tham số đang chọn; ở chế độ Đặt tay là mọi scene có vị trí đặt tay, để một quỹ đạo
    qua nhiều frame ra thành một track (chưa có vị trí nào thì xuất scene đang xem)."""
    name, fid, mode, kind = body.get("dataset", ""), body.get("scene", ""), body.get("mode", "p1"), body.get("kind")
    ds = get_ds(name)
    if fid not in ds["frames"] or mode not in ("none", "b0", "p1", "manual") or kind not in ("cvat", "cvat_push"):
        raise KeyError("scene/mode/kind")
    wx, k, seed = weather_args(body), int(num(body, "k", 3, 1, 6)), int(num(body, "seed", 42, 0, 10 ** 6))
    todo, labels = {fid: None}, None
    if mode == "manual":
        manual = body.get("manual") or {}
        if not isinstance(manual, dict) or len(manual) > MAX_QUICK or set(manual) - set(ds["frames"]):
            raise Oops(f"Danh sách scene đặt tay không khớp bộ dữ liệu đang chọn (tối đa {MAX_QUICK} scene mỗi lần xuất).", f"The manual scene list does not match the selected dataset (max {MAX_QUICK} scenes per export).")
        todo = {f: picks_arg(name, v) for f, v in sorted(manual.items())} or {fid: []}
    elif mode != "none":
        labels = labels_arg(name, body.get("labels"))
    auth = cvat_auth(cookie_header) if kind == "cvat_push" else None
    with COMPUTE:
        try:
            frames = {}
            for f, pk in todo.items():
                _, _, scene, boxes, *_ = play_compute(name, f, mode, wx, k, seed, labels, pk)
                MEM[f], src = scene, ds["frames"][f]
                # số trong hộp có thể là kiểu numpy: đổi về float thường để ghi JSON được
                boxes = [{**b, **{a: float(b[a]) for a in ("x", "y", "z", "length", "width", "height", "yaw")}} for b in boxes]
                frames[f] = {**{a: src[a] for a in ("group", "ts") if a in src}, "bin": "mem:" + f, "boxes": boxes}
            out = {"name": name, "frames": frames}
            images = context_images({"dataset": name}, out)
            n, m = tools.cvat(out, QUICK, images=images)
        finally:
            MEM.clear()
    n_img = sum(len(v) for v in images.values())
    n_syn = sum(bool(b.get("synthetic")) for f in frames.values() for b in f["boxes"])
    what = L(f"{n} scene, {m} cuboid (trong đó {n_syn} vật chèn), {n_img} ảnh camera",
             f"{n} scenes, {m} cuboids ({n_syn} inserted), {n_img} camera images")
    if kind == "cvat":
        return {"message": L(f"Đã xuất {what}.", f"Exported {what}."), "files": list(QUICK_FILES)}
    labels = sorted({b["label"] for f in frames.values() for b in f["boxes"]})
    tid = cvat_upload(auth, f"Labelking · Thử nhanh {time.strftime('%m%d-%H%M%S')}", labels, QUICK)
    return {"message": L(f"Đã tạo task #{tid} trong CVAT: {what}. {CVAT_HINT[0]}", f"Created CVAT task #{tid}: {what}. {CVAT_HINT[1]}"),
            "url": f"{auth['base']}/tasks/{tid}", "files": list(QUICK_FILES)}


def export(rid: str, kind: str, cookie: str | None = None) -> dict:
    if kind == "cvat_push":
        return cvat_push(rid, cookie)
    meta, d = run_detail(rid), run_dir(rid)
    if kind == "cvat":
        ds = load_ds(d / meta["final"])
        images = context_images(meta, ds)
        n, m = tools.cvat(ds, d / "cvat", images=images)
        n_img = sum(len(v) for v in images.values())
        return {"message": L(f"Đã xuất {n} scene, {m} cuboid, {n_img} ảnh camera.", f"Exported {n} scenes, {m} cuboids, {n_img} camera images."),
                "files": ["cvat/task.zip", "cvat/annotations.zip"]}
    if kind != "report":
        raise ValueError("kind")
    s, p, ins = meta["summary"], meta["params"], meta["insert"]
    lines = [f"# Báo cáo lô {meta['name']}", "",
             f"- Dữ liệu: `{meta['dataset']}`, {p['targets']} scene đích, {p['k']} vật mỗi scene, seed {p['seed']}.",
             f"- Cách chèn: {p['mode'].upper()}" + (", ưu tiên lớp hiếm" if p["balance"] else "")
             + (", theo bản mô tả cảnh" if meta.get("spec") else ", đặt tay từng vị trí" if p.get("manual") else "")
             + (", chỉ các lớp " + ", ".join(p["labels"]) if p.get("labels") else "") + ".",
             f"- Thời tiết: {json.dumps(p['weather'], ensure_ascii=False) if p['weather']['model'] != 'none' else 'trời quang'}.",
             "", "## Máy chấm", "",
             f"- Scene hợp lệ theo tiêu chí của đề (E1–E3): {s['valid_official_txt']}.",
             f"- Scene hợp lệ mở rộng (E1–E5): {s['valid_extended_txt']}.",
             f"- Vật chèn: {s['objects']}. Mã lỗi: " + (", ".join(f"{k} {v}" for k, v in s["codes"].items()) or "không có") + ".",
             f"- Tốc độ chèn: {ins['scenes_per_hour_machine']:,} scene/giờ máy.",
             f"- Chênh lệch lớp nhiều nhất ÷ ít nhất: {meta['balance']['imbalance'][0]}× → {meta['balance']['imbalance'][1]}×.",
             "", "## Người duyệt", ""]
    for h in meta["human"]:
        lines += [f"- **{h['reviewer']}**: {h['scenes_reviewed']} scene, hợp lệ {h['human_valid']}, "
                  f"{h['valid_scenes_per_human_hour']} scene hợp lệ/giờ công, đồng ý với checker {h['agree_with_checker']}"
                  + (f", bắt bẫy {h['traps_caught_by_human']}" if "traps_caught_by_human" in h else "") + "."]
    if not meta["human"]:
        lines.append("- Chưa có ai duyệt.")
    (d / "REPORT.md").write_text("\n".join(lines) + "\n")
    return {"message": L("Đã tạo báo cáo.", "Report created."), "files": ["REPORT.md"]}


def mcp_log(limit: int, path: Path | None = None) -> dict:
    """GET /api/mcp/log: các dòng cuối của nhật ký MCP (mới nhất trước), thống kê theo tool và theo phiên."""
    path = path or MCP_LOG
    # ponytail: đọc cả file mỗi lần hỏi; mcp_server.py giữ file dưới 5 MB nên vẫn nhanh
    lines = path.read_text(encoding="utf-8").splitlines()[-limit:] if path.exists() else []
    rows = []
    for ln in lines:
        try:
            rows.append(json.loads(ln))
        except ValueError:   # dòng đang ghi dở
            continue
    tools, sessions = {}, {}
    for r in rows:
        s = sessions.setdefault(r.get("session"), {"session": r.get("session"), "client": r.get("client"), "first": r.get("ts"), "calls": 0, "errors": 0})
        s["last"], s["client"] = r.get("ts"), r.get("client") or s["client"]
        if r.get("method") != "tools/call":
            continue
        t = tools.setdefault(r.get("tool"), {"tool": r.get("tool"), "calls": 0, "errors": 0, "ms": 0, "max_ms": 0})
        t["calls"], s["calls"] = t["calls"] + 1, s["calls"] + 1
        t["errors"] += not r.get("ok")
        s["errors"] += not r.get("ok")
        t["ms"] += r.get("ms") or 0
        t["max_ms"] = max(t["max_ms"], r.get("ms") or 0)
        t["last"] = r.get("ts")
    for t in tools.values():
        t["avg_ms"] = round(t.pop("ms") / t["calls"])
    return {"file": str(path), "entries": rows[::-1], "tools": sorted(tools.values(), key=lambda t: -t["calls"]),
            "sessions": sorted(sessions.values(), key=lambda s: s.get("last") or "", reverse=True)}


def delete_run(rid: str) -> dict:
    d = run_dir(rid)
    if JOB["id"] == rid:
        raise Oops("Lô đang chạy, chưa xoá được.", "The batch is running and cannot be deleted yet.")
    shutil.rmtree(d)
    return {"deleted": rid}


# ---------------------------------------------------------------- cài đặt, nhập dữ liệu, thư mục người dùng
def read_settings() -> dict:
    try:
        return json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def apply_settings():
    """Đưa cài đặt đã lưu vào tiến trình: khoá Claude API (biến môi trường có sẵn thì thắng) và địa chỉ CVAT."""
    global CVAT
    s = read_settings()
    if s.get("anthropic_key") and not os.environ.get("ANTHROPIC_API_KEY"):
        os.environ["ANTHROPIC_API_KEY"] = s["anthropic_key"]
    if CVAT_OK.fullmatch(s.get("cvat", "")):
        CVAT = s["cvat"]


def write_settings(s: dict):
    HOME.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")


def install_lang() -> str:
    """Ngôn ngữ người dùng chọn trong bộ cài (studio.ini cạnh file .exe); màn chào lần đầu chọn sẵn ngôn ngữ này."""
    ini = Path(sys.executable).parent / "studio.ini"
    m = re.search(r"^lang=(vi|en)\s*$", ini.read_text(encoding="utf-8", errors="ignore"), re.M) if getattr(sys, "frozen", False) and ini.is_file() else None
    return m.group(1) if m else ""


def install_components() -> list[str]:
    """Thành phần bổ sung người dùng tích trong bộ cài (studio.ini: components=blender,assets,bank,datasets); app hỏi tải một lần."""
    ini = Path(sys.executable).parent / "studio.ini"
    m = re.search(r"^components=([\w,]*)\s*$", ini.read_text(encoding="utf-8", errors="ignore"), re.M) if getattr(sys, "frozen", False) and ini.is_file() else None
    return [c for c in m.group(1).split(",") if c in ("blender", "assets", "bank", "datasets")] if m else []


def settings_view() -> dict:
    """Cài đặt cho giao diện: không bao giờ trả khoá API hay token, chỉ nói đã có hay chưa."""
    s = read_settings()
    return {"cvat": CVAT, "has_key": bool(os.environ.get("ANTHROPIC_API_KEY")), "key_saved": bool(s.get("anthropic_key")),
            "gh_token": bool(s.get("gh_token")), "update_check": s.get("update_check", True), "cvat_mode": cvat_mode(),
            "home": str(HOME), "data": str(DATA), "frozen": bool(getattr(sys, "frozen", False)), "version": support.VERSION,
            "install_lang": install_lang(), "dev_email": support.DEV_EMAIL, "ai": ai_cfg(),
            "ai_keys": {p: bool(ai_key(p)) for p, v in prompter.PROVIDERS.items() if v.get("key")},
            "ai_saved": {p: bool(s.get(v["key"])) for p, v in prompter.PROVIDERS.items() if v.get("key")},
            "clis": {p: bool(prompter.cli_path(p)) for p in ("claude-cli", "codex-cli")},
            "p1p2": P1P2, "blender": s.get("blender", ""), "assets": s.get("assets", ""), "install_components": install_components()}


def save_settings(body: dict) -> dict:
    s = read_settings()
    if "cvat" in body:
        url = str(body["cvat"]).strip().rstrip("/")
        if not CVAT_OK.fullmatch(url):
            raise Oops("Địa chỉ CVAT trên máy phải có dạng http://localhost:<cổng>, ví dụ http://localhost:8080.",
                       "The local CVAT address must look like http://localhost:<port>, e.g. http://localhost:8080.")
        s["cvat"] = url
    if "anthropic_key" in body:   # chuỗi rỗng = xoá khoá đã lưu
        key = str(body["anthropic_key"]).strip()
        if key and not key.startswith("sk-"):
            raise Oops("Khoá Claude API thường bắt đầu bằng sk-. Kiểm tra lại rồi dán lần nữa.", "Claude API keys start with sk-. Check it and paste again.")
        if key:
            s["anthropic_key"] = os.environ["ANTHROPIC_API_KEY"] = key
        else:
            if s.pop("anthropic_key", None) == os.environ.get("ANTHROPIC_API_KEY"):
                os.environ.pop("ANTHROPIC_API_KEY", None)
    if isinstance(body.get("ai"), dict):
        a, old = body["ai"], s.get("ai") or {}
        if a.get("provider") not in prompter.PROVIDERS or a.get("effort", "") not in ("", *prompter.CLAUDE_EFFORTS):
            raise KeyError("ai")
        check_base(str(a.get("base", "")).strip())
        s["ai"] = {"provider": a["provider"], "model": str(a.get("model", "")).strip()[:120], "effort": a.get("effort", ""),
                   "base": str(a.get("base", "")).strip()[:200], "deep": bool(a.get("deep", old.get("deep", False)))}
    for p, v in prompter.PROVIDERS.items():   # khoá của OpenAI, Gemini, nhà cung cấp tự điền; chuỗi rỗng = xoá
        k = v.get("key")
        if k and k != "anthropic_key" and k in body:
            key = str(body[k]).strip()
            if key and (len(key) > 400 or re.search(r"\s", key)):
                raise Oops("Khoá API có khoảng trắng hoặc quá dài. Dán lại đúng khoá.", "The API key has spaces or is too long. Paste it again.")
            if key:
                s[k] = key
            else:
                s.pop(k, None)
    for k in ("blender", "assets"):   # P1–P2 của bản cài: chỗ cài Blender, thư mục asset 3D; chuỗi rỗng = tự tìm
        if k in body:
            v = str(body[k]).strip()
            if v and not Path(v).exists():
                raise Oops(f"Không thấy {v} trên máy này.", f"{v} does not exist on this computer.")
            s[k] = v
    if body.get("lang") in ("vi", "en"):   # desktop.py đọc để trang chờ lần sau đúng ngôn ngữ
        s["lang"] = body["lang"]
    if "gh_token" in body:   # chuỗi rỗng = xoá
        tok = str(body["gh_token"]).strip()
        if tok and not re.fullmatch(r"(ghp_|github_pat_|gho_)[A-Za-z0-9_]{20,255}", tok):
            raise Oops("Token GitHub thường bắt đầu bằng github_pat_ hoặc ghp_. Kiểm tra lại rồi dán lần nữa.",
                       "GitHub tokens start with github_pat_ or ghp_.")
        if tok:
            s["gh_token"] = tok
        else:
            s.pop("gh_token", None)
    if "update_check" in body:
        s["update_check"] = bool(body["update_check"])
    write_settings(s)
    apply_settings()
    return settings_view()


def start_import(body: dict) -> dict:
    """Dựng data/<tên>.json từ một thư mục nuScenes (cùng việc với `adapters.py nusc`), chạy nền."""
    import adapters
    if IMPORT["busy"]:
        raise Oops("Đang nhập một bộ dữ liệu khác, chờ xong rồi thử lại.", "Another dataset import is running; wait for it to finish.")
    name = re.sub(r"[^a-z0-9_-]", "", str(body.get("name", "")).lower())[:40]
    if not name:
        raise Oops("Đặt tên bộ dữ liệu bằng chữ thường không dấu, số, gạch dưới hoặc gạch nối, ví dụ nusc_mini.", "Name the dataset with lowercase letters, digits, underscores or hyphens, e.g. nusc_mini.")
    if (DATA / f"{name}.json").exists() and not body.get("overwrite"):
        raise Oops(f"Đã có bộ dữ liệu {name}.json. Đặt tên khác, hoặc tích “Ghi đè”.", f"Dataset {name}.json already exists. Pick another name or tick “Overwrite”.")
    root = Path(str(body.get("root", "")).strip().strip('"'))
    version = str(body.get("version") or "v1.0-mini")
    if not (root / version).is_dir():
        found = sorted(p.name for p in root.glob("v1.0-*")) if root.is_dir() else []
        raise Oops(f"Không thấy thư mục {version} trong {root}. " + (f"Thư mục này có: {', '.join(found)}; chọn đúng phiên bản."
                   if found else "Chọn thư mục gốc nuScenes, là thư mục chứa samples/ và v1.0-mini/ (hoặc v1.0-trainval/)."),
                   f"No {version} folder in {root}. " + (f"It has: {', '.join(found)}; pick the matching version." if found
                   else "Pick the nuScenes root folder, the one that holds samples/ and v1.0-mini/ (or v1.0-trainval/)."))
    opt = {k: Path(str(body[k]).strip().strip('"')) if body.get(k) else None for k in ("seg_root", "map_root")}
    for k, p in opt.items():
        if p and not p.is_dir():
            raise Oops(f"Không thấy thư mục {p}.", f"Folder not found: {p}")
    IMPORT.update(busy=True, stage="Đọc bảng nuScenes và dựng danh sách frame (bộ mini mất chừng 1 phút)", error="", error_en="", done="")

    def work():
        try:
            ds = adapters.nusc(root, version, opt["seg_root"], opt["map_root"], None, bool(body.get("extra")))
            IMPORT["stage"] = "Ghi file bộ dữ liệu"
            DATA.mkdir(parents=True, exist_ok=True)
            core.save_ds(ds, DATA / f"{name}.json")
            IMPORT["done"] = f"{name}.json"
        except Exception as e:  # lỗi phải hiện lên giao diện
            IMPORT["error"] = IMPORT["error_en"] = f"{type(e).__name__}: {e}"
            traceback.print_exc()
            support.log_exception("server", "datasets.import", e)
        finally:
            IMPORT.update(busy=False, stage="")

    threading.Thread(target=work, daemon=True).start()
    return IMPORT


PROJECTS = HOME / "projects"   # tài liệu đang sửa của editor: {name, title, dataset, frames: {id: [vị trí]}, weather, seed, spec}
PROJECT_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")


def project_path(name: str) -> Path:
    if not PROJECT_ID.match(str(name)):
        raise Oops("Tên dự án chỉ gồm chữ thường không dấu, số và gạch nối.", "Project names may only use lowercase letters, digits and hyphens.")
    return PROJECTS / f"{name}.json"


def project_list() -> list[dict]:
    out = []
    for f in sorted(PROJECTS.glob("*.json"), key=lambda f: -f.stat().st_mtime):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        frames = d.get("frames") or {}
        out.append({"name": f.stem, "title": d.get("title") or f.stem, "dataset": d.get("dataset", ""), "frames": len(frames),
                    "objects": sum(len(v) for v in frames.values()), "updated": time.strftime("%Y-%m-%d %H:%M", time.localtime(f.stat().st_mtime))})
    return out


def project_get(name: str) -> dict:
    f = project_path(name)
    if not f.is_file():
        raise Oops(f"Không có dự án “{name}”.", f"Project “{name}” not found.")
    return {**json.loads(f.read_text(encoding="utf-8")), "name": name}


def project_save(body: dict) -> dict:
    """Ghi cả tài liệu. Vị trí đi qua picks_arg nên file trên đĩa luôn đúng dạng lô nhận; trường riêng của editor (id, author) giữ lại."""
    f, name = project_path(body.get("name", "")), str(body.get("dataset", ""))
    ds, frames = get_ds(name), body.get("frames") or {}
    if not isinstance(frames, dict) or len(frames) > MAX_QUICK or set(frames) - set(ds["frames"]):
        raise Oops("Danh sách frame của dự án không khớp bộ dữ liệu.", "The project's frame list does not match the dataset.")
    keep = lambda p: {k: p[k] for k in ("id", "author", "pending", "edited", "asset") if k in p}
    wx = body.get("weather") if isinstance(body.get("weather"), dict) else {}
    doc = {"title": str(body.get("title") or body["name"])[:80], "dataset": name, "seed": int(num(body, "seed", 42, 0, 10 ** 6)),
           "weather": weather_args({**wx, "weather": wx.get("model", "none")}), "spec": body.get("spec") if isinstance(body.get("spec"), dict) else None,
           "source_run": str(body.get("source_run") or "")[:40],
           "frames": {fid: [{**q, **keep(p)} for q, p in zip(picks_arg(name, v), v)] for fid, v in sorted(frames.items()) if v}}
    PROJECTS.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(f)   # ghi xong mới đổi tên: không để lại file dở
    return {"name": f.stem, "saved": time.strftime("%H:%M:%S")}


def project_delete(name: str) -> dict:
    project_path(name).unlink(missing_ok=True)
    return {"deleted": name}


# ---------------------------------------------------------------- cảnh 3D (worldbake.py, worldmodels.py)
WORLD = {"key": None, "stage": "", "failed": None, "error": ""}   # một cảnh bake một lúc, chạy nền; giao diện hỏi lại
WORLD_FILE = re.compile(r"ground\.jpg|height\.bin|points\.bin|colors\.bin|cam/CAM_[A-Z_]+_[0-9]{4}\.jpg")
WORLD_MODEL = re.compile(r"[a-z_]+/[A-Za-z0-9_]+\.glb")
WORLD_TYPES = {".jpg": "image/jpeg", ".bin": "application/octet-stream", ".glb": "model/gltf-binary"}
KEEP = [("Cache-Control", "private, max-age=31536000, immutable")]   # địa chỉ kèm ?v=<lần bake> nên file không bao giờ đổi


def world_dir(name: str, scene: str) -> Path:
    ds_path(name)
    if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,79}", scene):
        raise Oops("Tên cảnh không hợp lệ.", "Invalid scene name.")
    return DATA / "worldcache" / Path(name).stem / scene


def world_state(name: str, scene: str) -> dict:
    """Cảnh 3D đã bake thì trả meta; chưa thì bake nền (khoảng nửa phút) và trả tiến độ để giao diện hỏi lại."""
    import worldbake
    d, key = world_dir(name, scene), f"{name}/{scene}"
    mf = d / "meta.json"
    if WORLD["key"] != key and mf.is_file():
        meta = json.loads(mf.read_text(encoding="utf-8"))
        if meta.get("version") == worldbake.VERSION:
            return {"ready": True, "meta": meta, "v": int(mf.stat().st_mtime)}
    if WORLD["failed"] == key:
        WORLD["failed"] = None
        raise Oops(f"Không dựng được cảnh 3D: {WORLD['error']}", f"Could not build the 3D scene: {WORLD['error']}")
    if WORLD["key"] is None:
        WORLD.update(key=key, stage="", failed=None, error="")

        def run():
            try:
                worldbake.bake(get_ds(name), scene, d, say=lambda s: WORLD.update(stage=s))
            except Exception as e:
                support.log_exception("server", f"worldbake {key}", e)
                WORLD.update(failed=key, error=str(e))
            WORLD["key"] = None
        threading.Thread(target=run, daemon=True).start()
    return {"ready": False, "stage": WORLD["stage"], "waiting": WORLD["key"] != key}


def ui_file(rel: str) -> Path | None:
    """File tĩnh của giao diện trong ui/; chặn đường dẫn ra ngoài thư mục và đuôi lạ."""
    base = (ROOT / "ui").resolve()
    p = (base / rel).resolve()
    return p if p.is_relative_to(base) and p.suffix in UI_TYPES and p.is_file() else None


# ---------------------------------------------------------------- HTTP
# Dải 6 camera của Cảnh 3D mở khoảng 70 kết nối mỗi giây khi ảnh chưa nằm trong cache trình duyệt; hàng chờ mặc định (5) làm rớt bớt ảnh.
# Đặt trên lớp gốc để cả desktop.py và webhost.py (tự tạo ThreadingHTTPServer) cùng hưởng.
ThreadingHTTPServer.request_queue_size = 128


class Handler(BaseHTTPRequestHandler):
    def send(self, code, body, ctype="application/json", extra=()):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if not any(k == "Cache-Control" for k, _ in extra):   # file của cảnh 3D đã bake tự đặt hạn lưu riêng
            self.send_header("Cache-Control", "no-store")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def local(self) -> bool:
        """Chặn trang web khác gọi vào server trên máy: Host phải là máy này, Origin (nếu có) cũng vậy."""
        ok = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in ok and (origin is None or origin.split("//")[-1] in ok)

    def route(self, method: str):
        u = urlparse(self.path)
        q, parts = parse_qs(u.query), [p for p in u.path.split("/") if p]
        if not self.local():
            return self.send(403, {"error": "chỉ nhận yêu cầu từ chính máy này"})
        TLS.lang = "en" if self.headers.get("X-Lang") == "en" else "vi"
        try:
            if method == "GET" and parts in ([], ["studio"]):   # Scene Studio là giao diện chính; /studio giữ lại cho đường dẫn cũ
                return self.send(200, (ROOT / "ui" / "studio" / "index.html").read_bytes(), "text/html; charset=utf-8")
            if method == "GET" and parts == ["classic"]:   # giao diện cũ: nhập dữ liệu, kho vật, nhật ký lỗi, CVAT
                return self.send(200, (ROOT / "app.html").read_bytes(), "text/html; charset=utf-8")
            if method == "GET" and parts[:1] == ["ui"] and (f := ui_file("/".join(parts[1:]))):
                return self.send(200, f.read_bytes(), UI_TYPES[f.suffix])
            if parts[:1] != ["api"]:
                return self.send(404, {"error": "không có trang này"})
            body = {}
            if method == "POST":
                if self.headers.get("Content-Type") != "application/json":  # form của trang khác không gửi được kiểu này
                    return self.send(415, {"error": "cần application/json"})
                size = int(self.headers.get("Content-Length", 0) or 0)
                if size > 8 * 1024 * 1024:   # lớn nhất là file .obj 5 MB gói trong JSON
                    return self.send(413, {"error": "yêu cầu quá 8 MB"})
                body = json.loads(self.rfile.read(size) or b"{}")
            a = parts[1:]
            if a == ["projects"]:
                return self.send(200, project_save(body) if method == "POST" else project_list())
            if len(a) == 2 and a[0] == "projects" and method == "GET":
                return self.send(200, project_get(a[1]))
            if len(a) == 3 and a[0] == "projects" and a[2] == "delete" and method == "POST":
                return self.send(200, project_delete(a[1]))
            if method == "GET" and a == ["datasets"]:
                return self.send(200, [ds_summary(n) for n in dataset_names()])
            if method == "GET" and a == ["job"]:
                return self.send(200, JOB)
            if method == "POST" and a == ["job", "cancel"]:
                JOB["cancel"] = bool(JOB["id"])
                return self.send(200, JOB)
            if method == "POST" and a == ["errors", "mail"]:   # chỉ mở thư tới email dev ghi sẵn trong support.py, không tới địa chỉ do trang gửi lên
                if not support.DEV_EMAIL:
                    raise Oops("Chưa có email nhận báo lỗi trong bản này.", "No bug-report email is set in this build.")
                support.open_path("mailto:" + support.DEV_EMAIL + "?" + urlencode({"subject": str(body.get("subject", ""))[:200],
                                                                               "body": str(body.get("body", ""))[:1500]}, quote_via=quote))
                return self.send(200, {"ok": True})
            if a == ["settings"]:
                return self.send(200, save_settings(body) if method == "POST" else settings_view())
            if a == ["datasets", "import"]:
                return self.send(200, start_import(body) if method == "POST" else IMPORT)
            if method == "POST" and a == ["open-folder"]:   # mở thư mục dữ liệu trong Explorer, Finder hoặc trình quản lý file
                (DATA if body.get("what") == "data" else HOME).mkdir(parents=True, exist_ok=True)
                support.open_path(DATA if body.get("what") == "data" else HOME)
                return self.send(200, {"ok": True})
            if a == ["errors"]:   # nhật ký lỗi: GET đọc, POST ghi lỗi của giao diện (JS)
                if method == "POST":
                    support.log_error("ui", str(body.get("where", "")), str(body.get("message", "")), str(body.get("detail", "")),
                                      "user" if body.get("level") == "user" else "error")
                    return self.send(200, {"ok": True})
                return self.send(200, {"errors": support.read_errors(int(num(q, "limit", 500, 1, 2000))), "file": str(support.log_path())})
            if method == "POST" and a == ["errors", "clear"]:
                support.clear_errors()
                return self.send(200, {"ok": True})
            if method == "POST" and a == ["errors", "export"]:   # gói zip ở <dữ liệu>/exports, rồi mở thư mục chứa nó
                path = support.export_report({"ui": body.get("ui") or {}})
                if body.get("reveal"):
                    support.reveal(path)
                return self.send(200, {"path": str(path), "name": path.name})
            if method == "GET" and a[:2] == ["errors", "file"] and len(a) == 3 and re.fullmatch(r"studio-error-report-[0-9-]+\.zip", a[2]) \
                    and (HOME / "exports" / a[2]).is_file():
                return self.send(200, (HOME / "exports" / a[2]).read_bytes(), "application/zip",
                                 [("Content-Disposition", f'attachment; filename="{a[2]}"')])
            if method == "GET" and a == ["about"]:
                return self.send(200, {**support.system_info(), "docker": support.docker_state(), "has_key": bool(os.environ.get("ANTHROPIC_API_KEY"))})
            if method == "GET" and a == ["update"]:
                return self.send(200, support.check_update(read_settings().get("gh_token", "")))
            if a == ["update", "download"]:
                return self.send(200, support.start_download(read_settings().get("gh_token", ""), body.get("asset") or {}) if method == "POST" else support.UPD)
            if method == "POST" and a == ["update", "install"]:
                return self.send(200, support.run_installer())
            if method == "GET" and a == ["cvat", "status"]:
                return self.send(200, cvat_status(self.headers.get("Cookie")))
            if method == "POST" and a == ["cvat", "settings"]:
                return self.send(200, cvat_settings(body, self.headers.get("Cookie")))
            if method == "POST" and a == ["cvat", "login"]:
                return self.send(200, cvat_login(body))
            if method == "POST" and a == ["cvat", "docker"]:
                return self.send(200, support.start_docker())
            if method == "POST" and a == ["cvat", "start"]:
                return self.send(200, support.start_cvat())
            if a == ["cvat", "install"]:
                return self.send(200, support.install_cvat() if method == "POST" else support.INSTALL)
            if a[:1] == ["components"]:   # thành phần bổ sung (components.py): Blender, asset 3D, kho ảnh mẫu, bộ dữ liệu đầu vào
                import components
                if method == "POST" and len(a) == 2:
                    components.install(a[1], read_settings().get("gh_token", ""), HOME)
                return self.send(200, components.scan(read_settings(), HOME))
            if method == "GET" and a == ["frames"]:
                ds = get_ds(q.get("dataset", [""])[0])
                seen, out = Counter(), []
                for fid, fr in sorted(ds["frames"].items(), key=lambda kv: (str(kv[1].get("group")), kv[1]["bin"])):
                    seen[fr.get("group")] += 1
                    out.append({"id": fid, "name": f"{fr.get('group') or fid} · " + L(f"khung {seen[fr.get('group')]} · {len(fr['boxes'])} nhãn",
                                                                                   f"frame {seen[fr.get('group')]} · {len(fr['boxes'])} labels")})
                return self.send(200, {"frames": out, "flip": ds.get("name", "").startswith("vf"), "meshes": mesh.names(), "mesh_class": mesh.CLASS,
                                       "sequence": all("pose" in f for f in ds["frames"].values())})
            if method == "GET" and a == ["datasets", "brief"]:
                return self.send(200, ds_brief(q.get("dataset", [""])[0]))
            if method == "POST" and a == ["frames", "find"]:
                return self.send(200, find_frames(body.get("dataset", ""), body.get("where") or {},
                                                  int(num(body, "length", 1, 1, 40)), int(num(body, "limit", 20, 1, 100))))
            if method == "GET" and a == ["frames", "describe"]:
                with COMPUTE:
                    return self.send(200, frame_brief(q.get("dataset", [""])[0], q.get("frame", [""])[0], q.get("image", ["0"])[0] == "1"))
            if method == "GET" and a == ["mcp", "log"]:
                return self.send(200, mcp_log(int(num(q, "limit", 500, 1, 5000))))
            if method == "GET" and a == ["spec", "reference"]:
                return self.send(200, spec_reference())
            if method == "POST" and a == ["spec", "preview"]:
                with COMPUTE:
                    return self.send(200, spec_preview(body))
            if method == "GET" and a == ["bank"]:
                with COMPUTE:
                    return self.send(200, bank_list(q))
            if method == "GET" and a == ["bank", "item"]:
                with COMPUTE:
                    return self.send(200, bank_item(q.get("dataset", [""])[0], q.get("id", [""])[0]))
            if method == "POST" and a == ["bank", "exclude"]:
                return self.send(200, bank_exclude(body))
            if method == "GET" and a == ["bank", "sources"]:
                with COMPUTE:
                    return self.send(200, bank_sources_view(q.get("dataset", [""])[0]))
            if method == "POST" and a == ["bank", "sources"]:
                with COMPUTE:
                    return self.send(200, bank_sources_set(body))
            if method == "GET" and a == ["ai", "models"]:
                return self.send(200, ai_models(q))
            if a == ["prompt"]:
                return self.send(200, run_prompt(body) if method == "POST" else prompt_state())
            if method == "GET" and a == ["meshes", "points"]:
                return self.send(200, mesh_card(q.get("name", [""])[0]))
            if method == "POST" and a == ["meshes"]:
                return self.send(200, add_mesh(body))
            if method == "POST" and a == ["place"]:
                with COMPUTE:
                    return self.send(200, place_zone(body))
            if method == "POST" and a == ["trajectory"]:
                with COMPUTE:
                    return self.send(200, make_trajectory(body))
            if method == "GET" and a == ["world"]:
                return self.send(200, world_state(q.get("dataset", [""])[0], q.get("scene", [""])[0]))
            if method == "GET" and a == ["world", "file"] and WORLD_FILE.fullmatch(q.get("name", [""])[0]) \
                    and (f := world_dir(q.get("dataset", [""])[0], q.get("scene", [""])[0]) / q["name"][0]).is_file():
                return self.send(200, f.read_bytes(), WORLD_TYPES[f.suffix], KEEP)
            if method == "GET" and a == ["world", "models"]:
                f = DATA / "worldmodels" / "index.json"
                return self.send(200, json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {})
            if method == "GET" and a == ["world", "model"] and WORLD_MODEL.fullmatch(q.get("file", [""])[0]) \
                    and (f := DATA / "worldmodels" / q["file"][0]).is_file():
                return self.send(200, f.read_bytes(), WORLD_TYPES[f.suffix], KEEP)
            if method == "GET" and a == ["play"]:
                if q.get("mode") == ["none"] and q.get("weather", ["none"]) == ["none"]:
                    return self.send(200, play(q))
                with COMPUTE:
                    return self.send(200, play(q))
            if method == "GET" and a == ["play", "camera"]:
                with COMPUTE:
                    return self.send(200, play_camera(q), "image/jpeg")
            if method == "POST" and a == ["play", "export"]:
                return self.send(200, quick_export(body, self.headers.get("Cookie")))
            if method == "GET" and a[:2] == ["quick", "file"] and len(a) == 3 and a[2] in QUICK_FILES and (QUICK / a[2]).is_file():
                return self.send(200, (QUICK / a[2]).read_bytes(), "application/zip",
                                 [("Content-Disposition", f'attachment; filename="thu-nhanh-{a[2]}"')])
            if a == ["runs"]:
                return self.send(200, start_run(body) if method == "POST" else list_runs())
            if len(a) >= 2 and a[0] == "runs":
                rid, rest = a[1], a[2:]
                if method == "GET" and not rest:
                    return self.send(200, run_detail(rid))
                if method == "GET" and rest == ["scenes"]:
                    return self.send(200, scene_list(rid, q.get("reviewer", [""])[0]))
                if method == "GET" and rest == ["scene"]:
                    with COMPUTE:
                        return self.send(200, scene_view(rid, q.get("sid", [""])[0], q.get("blind", ["1"])[0] == "1"))
                if method == "GET" and rest == ["camera"]:
                    with COMPUTE:
                        return self.send(200, scene_camera(rid, q), "image/jpeg")
                if method == "GET" and rest[:1] == ["file"] and "/".join(rest[1:]) in FILES:
                    name = "/".join(rest[1:])
                    ctype = "image/png" if name.endswith(".png") else "application/octet-stream"
                    disp = [] if name.endswith(".png") else [("Content-Disposition", f'attachment; filename="{rid}-{Path(name).name}"')]
                    return self.send(200, (run_dir(rid) / name).read_bytes(), ctype, disp)
                if method == "POST" and rest == ["review"]:
                    return self.send(200, save_review(rid, body))
                if method == "POST" and rest == ["export"]:
                    return self.send(200, export(rid, body.get("kind"), self.headers.get("Cookie")))
                if method == "POST" and rest == ["delete"]:
                    return self.send(200, delete_run(rid))
            return self.send(404, {"error": "không có API này"})
        except Oops as e:   # lỗi người dùng sửa được: ghi nhật ký mức "user" để biết chỗ nào khó hiểu
            support.log_error("server", f"{method} {u.path}", e.en, level="user")
            return self.send(400, {"error": L(str(e), e.en)})
        except ConnectionError:   # trang đóng hoặc tải lại giữa chừng: không ai nhận câu trả lời, không phải lỗi
            return None
        except (KeyError, ValueError, FileNotFoundError) as e:
            support.log_error("server", f"{method} {u.path}", f"{type(e).__name__}: {e}", traceback.format_exc(), "error")
            return self.send(400, {"error": str(e).strip("'")})
        except Exception as e:  # lỗi lạ: vẫn trả câu báo lỗi đọc được thay vì cắt kết nối
            traceback.print_exc()
            support.log_exception("server", f"{method} {u.path}", e)
            return self.send(500, {"error": L(f"Lỗi bên trong Studio ({type(e).__name__}: {e}). Đã ghi vào Nhật ký lỗi.",
                                              f"Internal Studio error ({type(e).__name__}: {e}). Saved to the error log.")})

    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")

    def log_message(self, fmt, *args):  # chỉ in lỗi
        if len(args) > 1 and str(args[1]).startswith(("4", "5")):
            super().log_message(fmt, *args)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8932)
    ap.add_argument("--cvat", help=f"địa chỉ CVAT trên máy cho nút 'Đẩy sang CVAT' (mặc định {CVAT}, hoặc địa chỉ đã lưu ở Cài đặt)")
    a = ap.parse_args()
    PORT = a.port
    apply_settings()
    if a.cvat:   # --cvat ghi rõ thì thắng địa chỉ trong Cài đặt
        CVAT = a.cvat.rstrip("/")
    if not CVAT_OK.fullmatch(CVAT):
        ap.error("--cvat chỉ nhận CVAT chạy trên chính máy này, ví dụ http://localhost:8080")
    RUNS.mkdir(parents=True, exist_ok=True)
    print(f"Mở http://localhost:{PORT}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
