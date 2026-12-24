"""mesh.py — vật nguồn từ mô hình 3D, cho lớp mà dữ liệu thật không có (bò, trâu trên đường).

Không dán điểm của cảm biến khác: bắn lại đúng chùm tia của scene đích vào lưới tam giác. Chùm tia lấy từ chính scene:
  - có cột ring (nuScenes): mỗi vòng quét một góc ngẩng (trung vị của vòng đó), bước góc phương vị = 2π / số điểm vòng dày nhất;
  - không có: dùng hướng của các điểm scene trong vùng góc của vật (thiếu tia ở chỗ scene không có điểm, ví dụ nền trời).
Che khuất với scene và bóng của vật do insert.fit xử lý như mọi vật chèn khác.

Mô hình: bò và trâu dựng sẵn bằng hình học (đủ cho LiDAR 32 tia: ở 20 m con bò chỉ nhận 4–6 vòng quét), hoặc file
meshes/<tên lớp>.obj do người dùng đặt vào (đơn vị mét, trục x = hướng đầu, trục z = lên trên).

  python3 mesh.py   # tự kiểm
"""
from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path

import numpy as np

DIR = Path(__file__).resolve().parent / "meshes"   # app.py đổi sang thư mục dữ liệu người dùng (file .obj người dùng nhập)
BUNDLED = Path(__file__).resolve().parent / "meshes"   # mô hình GLB đã xuất sẵn, đóng kèm app (p1_p2/export_meshes.py)
BUILTIN = {"cow": (2.3, 0.75, 1.45, False), "buffalo": (2.6, 0.95, 1.55, True),   # dài, rộng, cao (m), có sừng
           "dog": (0.9, 0.3, 0.6, False), "goat": (1.2, 0.4, 0.85, False), "deer": (1.8, 0.5, 1.4, False)}
# ponytail: mọi con dùng chung một khung bốn chân, chỉ khác kích thước; cần dáng riêng (chân hươu dài) thì đặt file .obj
# Mô hình là một biến thể của lớp có sẵn: hộp nhãn mang tên lớp đó (Thư viện gộp chúng thành một mục).
CLASS = {"baby_standing": "pedestrian_child", "zombie_dog": "dog", "goat_warrior": "goat", "motorcycle_cargo": "motorcycle",
         "motorcycle_long": "motorcycle"}
MAX_OBJ = 5 * 1024 * 1024   # file .obj người dùng nhập: tối đa 5 MB, 200 nghìn đỉnh, 400 nghìn mặt
NOISE_M = 0.015   # nhiễu khoảng cách dọc tia
MAX_RAYS = 20000  # ponytail: vật sát cảm biến chiếm góc rất rộng; cắt số tia để phép giao tia–tam giác không phình bộ nhớ


def _ellipsoid(centre, radii, n=8):
    """Lưới tam giác của một ellipsoid: n vĩ tuyến × 2n kinh tuyến."""
    lat, lon = np.linspace(0, math.pi, n + 1), np.linspace(0, 2 * math.pi, 2 * n, endpoint=False)
    v = np.array([[math.sin(a) * math.cos(b), math.sin(a) * math.sin(b), math.cos(a)] for a in lat for b in lon])
    f = []
    for i in range(n):
        for j in range(2 * n):
            a, b = i * 2 * n + j, i * 2 * n + (j + 1) % (2 * n)
            f += [(a, b, a + 2 * n), (b, b + 2 * n, a + 2 * n)]
    return v * radii + centre, np.array(f)


def _box(lo, hi):
    lo, hi = np.array(lo, float), np.array(hi, float)
    v = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)]) * (hi - lo) + lo
    f = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]
    return v, np.array(f)


def _prism(poly, z0, z1):
    """Lăng trụ đứng: đa giác lồi poly (n×2) kéo từ z0 lên z1."""
    P, n = np.asarray(poly, float), len(poly)
    V = np.vstack([np.column_stack([P, np.full(n, z0)]), np.column_stack([P, np.full(n, z1)])])
    F = [(i, (i + 1) % n, n + (i + 1) % n) for i in range(n)] + [(i, n + (i + 1) % n, n + i) for i in range(n)]
    F += [(0, i + 1, i) for i in range(1, n - 1)] + [(n, n + i, n + i + 1) for i in range(1, n - 1)]
    return V, np.array(F)


def _circle(r, k=12):
    a = np.linspace(0, 2 * math.pi, k, endpoint=False)
    return np.column_stack([r * np.cos(a), r * np.sin(a)])


def _log(x0, x1, y, r):
    """Khúc gỗ tròn nằm ngang dọc trục x, bán kính r, chạm đất."""
    V, F = _prism(_circle(r, 8), x0, x1)
    return V[:, [2, 0, 1]] + [0, y, r], F


def _join(parts):
    """Gộp các khối thành một lưới; gốc ở mặt đất, giữa vật theo x và y."""
    V, F, n = [], [], 0
    for v, f in parts:
        V.append(v)
        F.append(f + n)
        n += len(v)
    V = np.vstack(V)
    return V - [(V[:, 0].min() + V[:, 0].max()) / 2, (V[:, 1].min() + V[:, 1].max()) / 2, V[:, 2].min()], np.vstack(F)


def quadruped(length: float, width: float, height: float, horns: bool = False):
    """Con vật bốn chân dựng từ ellipsoid (thân, cổ, đầu) và hộp (chân, sừng). Trả (đỉnh, tam giác); gốc ở mặt đất, giữa thân."""
    parts = [_ellipsoid((0, 0, 0.64), (0.40, 0.50, 0.26)),            # thân (toạ độ chuẩn hoá: dài, rộng, cao = 1)
             _ellipsoid((0.40, 0, 0.74), (0.14, 0.22, 0.14), 6),      # cổ
             _ellipsoid((0.50, 0, 0.80), (0.10, 0.20, 0.11), 6)]      # đầu
    for sx in (-0.28, 0.28):
        for sy in (-0.30, 0.30):
            parts.append(_box((sx - 0.035, sy - 0.10, 0), (sx + 0.035, sy + 0.10, 0.50)))  # chân
    if horns:
        for sy in (-1, 1):
            parts.append(_box((0.44, sy * 0.18, 0.88), (0.50, sy * 0.50, 0.93)))           # sừng ngang
    V, F = _join(parts)
    return V / np.ptp(V, axis=0) * [length, width, height], F


def _rider(x, dz=0.0, y=0.0):
    """Thân và đầu một người ngồi; dz: ngồi cao/thấp hơn yên xe máy."""
    return [_ellipsoid((x, y, 1.15 + dz), (0.22, 0.2, 0.4), 6), _ellipsoid((x + 0.05, y, 1.65 + dz), (0.12, 0.11, 0.13), 6)]


def _moto():
    """Xe máy có người lái: hai bánh, thân xe, người."""
    return [_box((0.55, -0.05, 0), (1.05, 0.05, 0.6)), _box((-0.85, -0.05, 0), (-0.35, 0.05, 0.6)), _box((-0.45, -0.18, 0.35), (0.7, 0.18, 0.75)), *_rider(0.05)]


# Vật rơi trên đường và xe đặc trưng giao thông Việt Nam: hình học thô, kích thước theo vật thật thường gặp (m).
# ponytail: chưa khớp với điểm quét thật của các vật này (không bộ LiDAR công khai nào có nhãn riêng cho chúng).
SHAPES = {
    "tire": lambda: _prism(_circle(0.33), 0, 0.22),                                    # lốp xe nằm trên đường
    "cargo_box": lambda: _box((-0.3, -0.25, 0), (0.3, 0.25, 0.45)),                    # thùng hàng rơi
    "branch": lambda: _join([_log(-1.5, 1.5, 0, 0.09), _box((-0.9, 0, 0.05), (-0.84, 0.8, 0.12)),
                             _box((0.2, -0.7, 0.05), (0.26, 0, 0.12)), _box((0.9, 0, 0.05), (0.96, 0.6, 0.1))]),   # cành cây gãy
    "vendor_cart": lambda: _join([_box((-0.8, -0.4, 0.55), (0.8, 0.4, 0.95)),          # xe đẩy hàng rong: thùng
                                  *[_box((sx - 0.04, sy - 0.04, 0), (sx + 0.04, sy + 0.04, 0.55)) for sx in (-0.7, 0.7) for sy in (-0.33, 0.33)],
                                  _box((-0.75, -0.02, 0.95), (-0.7, 0.02, 1.85)), _box((0.7, -0.02, 0.95), (0.75, 0.02, 1.85)),   # cột
                                  _box((-0.95, -0.55, 1.85), (0.95, 0.55, 1.9)),                                                  # mái che
                                  _box((-1.15, -0.3, 0.85), (-0.8, -0.27, 0.9)), _box((-1.15, 0.27, 0.85), (-0.8, 0.3, 0.9))]),  # tay đẩy
    "motorcycle_cargo": lambda: _join([_box((0.55, -0.05, 0), (1.05, 0.05, 0.6)), _box((-0.85, -0.05, 0), (-0.35, 0.05, 0.6)),  # hai bánh
                                       _box((-0.45, -0.18, 0.35), (0.7, 0.18, 0.75)),                                          # thân xe
                                       _ellipsoid((0.05, 0, 1.15), (0.22, 0.2, 0.4), 6), _ellipsoid((0.1, 0, 1.65), (0.12, 0.11, 0.13), 6),  # người lái
                                       _box((-1.0, -0.7, 0.75), (-0.15, 0.7, 1.85))]),                                         # kiện hàng rộng hơn xe
    "motorcycle_long": lambda: _join([*_moto(), _box((-2.6, 0.22, 0.85), (2.4, 0.42, 1.0))]),   # xe máy chở bó ống dài 5 m bên hông
    "tricycle_cargo": lambda: _join([_box((0.95, -0.05, 0), (1.5, 0.05, 0.55)), _box((-0.1, -0.18, 0.35), (1.2, 0.18, 0.75)),     # xe ba gác: đầu xe máy
                                     *_rider(0.35), _box((-1.6, -0.6, 0.5), (-0.1, 0.6, 0.6)),                                   # sàn thùng
                                     *[_box((-1.6, y - 0.02, 0.6), (-0.1, y + 0.02, 0.95)) for y in (-0.58, 0.58)],              # hai thành thùng
                                     *[_box((-1.15, y - 0.05, 0), (-0.6, y + 0.05, 0.55)) for y in (-0.55, 0.55)]]),              # hai bánh sau
    "cyclo": lambda: _join([_box((-1.15, -0.04, 0), (-0.55, 0.04, 0.6)), *_rider(-0.6, 0.35), _box((-0.6, -0.04, 0.4), (0.1, 0.04, 0.5)),   # xích lô: người đạp phía sau
                            *[_box((0.2, y - 0.03, 0), (0.8, y + 0.03, 0.6)) for y in (-0.45, 0.45)],                             # hai bánh trước
                            _box((0.1, -0.4, 0.4), (0.8, 0.4, 0.6)), _box((0.05, -0.4, 0.6), (0.12, 0.4, 1.5)),                   # ghế khách
                            _box((0.05, -0.42, 1.5), (0.75, 0.42, 1.55))]),                                                       # mui
    "street_stall": lambda: _join([_prism(_circle(1.2), 2.2, 2.26), _box((-0.03, -0.03, 0), (0.03, 0.03, 2.2)),                   # quán cóc vỉa hè: ô
                                   _box((-0.9, -0.3, 0.35), (-0.3, 0.3, 0.42)), _box((0.3, -0.3, 0.35), (0.9, 0.3, 0.42)),        # hai bàn thấp
                                   *[_box((x - 0.14, y - 0.14, 0), (x + 0.14, y + 0.14, 0.28)) for x in (-0.6, 0.6) for y in (-0.6, 0.6)],   # ghế nhựa
                                   *_rider(-0.6, -0.45, 0.6), *_rider(0.6, -0.45, -0.6)]),                                        # hai người ngồi
    "wedding_tent": lambda: _join([*[_box((x - 0.04, y - 0.04, 0), (x + 0.04, y + 0.04, 2.6)) for x in (-2.4, 0, 2.4) for y in (-1.5, 1.5)],   # rạp cưới: cột
                                   _box((-2.5, -1.6, 2.6), (2.5, 1.6, 2.7)), _box((-2.4, 1.46, 0.3), (2.4, 1.5, 2.6)),            # mái và phông một bên
                                   *[_prism(_circle(0.5) + [x, 0], 0.0, 0.75) for x in (-1.4, 0, 1.4)]]),                         # ba bàn tròn
    "sand_pile": lambda: _join([_prism(_circle(r, 14), z, z + 0.15) for r, z in ((1.3, 0), (1.12, 0.15), (0.92, 0.3), (0.7, 0.45), (0.45, 0.6), (0.2, 0.75))]),   # đống cát xây dựng
}


def load_obj(path: Path):
    """Đọc OBJ tối thiểu: dòng v và f (đa giác được tách hình quạt; chỉ số âm và dạng a/b/c đều nhận)."""
    V, F = [], []
    for line in Path(path).read_text(errors="replace").splitlines():
        p = line.split()
        if p[:1] == ["v"]:
            V.append([float(x) for x in p[1:4]])
        elif p[:1] == ["f"]:
            idx = [int(t.split("/")[0]) for t in p[1:]]
            idx = [i - 1 if i > 0 else len(V) + i for i in idx]
            F += [(idx[0], idx[k], idx[k + 1]) for k in range(1, len(idx) - 1)]
    if not V or not F:
        raise ValueError(f"{path}: không đọc được đỉnh hoặc mặt nào")
    V = np.array(V)
    return V - [(V[:, 0].min() + V[:, 0].max()) / 2, (V[:, 1].min() + V[:, 1].max()) / 2, V[:, 2].min()], np.array(F)


def clean_obj(text: str) -> str:
    """Kiểm một file .obj người dùng gửi lên rồi trả bản chỉ còn dòng v và f (bỏ vật liệu, texture, lệnh lạ).
    Từ chối: quá lớn, số không hữu hạn, chỉ số mặt sai, kích thước ngoài 0,1–20 m."""
    if len(text.encode()) > MAX_OBJ:
        raise ValueError("File .obj quá 5 MB.")
    V, F, out = [], 0, []
    for line in text.splitlines():
        p = line.split()
        if p[:1] == ["v"]:
            try:
                v = [float(x) for x in p[1:4]]
            except ValueError:
                raise ValueError(f"Dòng đỉnh hỏng: {line[:60]}") from None
            if len(v) != 3 or not all(map(math.isfinite, v)):
                raise ValueError(f"Dòng đỉnh hỏng: {line[:60]}")
            V.append(v)
            out.append("v %r %r %r" % tuple(v))
        elif p[:1] == ["f"]:
            try:
                idx = [int(t.split("/")[0]) for t in p[1:]]
            except ValueError:
                raise ValueError(f"Dòng mặt hỏng: {line[:60]}") from None
            if len(idx) < 3 or not all(-len(V) <= i <= len(V) and i != 0 for i in idx):
                raise ValueError(f"Dòng mặt trỏ tới đỉnh không có: {line[:60]}")
            F += len(idx) - 2
            out.append("f " + " ".join(str(i) for i in idx))
    if not V or not F:
        raise ValueError("Không đọc được đỉnh hoặc mặt nào (cần dòng 'v x y z' và 'f a b c').")
    if len(V) > 200_000 or F > 400_000:
        raise ValueError("Mô hình quá chi tiết: tối đa 200 nghìn đỉnh và 400 nghìn mặt.")
    ext = np.ptp(np.array(V), axis=0)
    if ext.max() > 20 or ext.max() < 0.1:
        raise ValueError(f"Kích thước {ext.round(2).tolist()} m nằm ngoài 0,1–20 m. File phải tính bằng mét.")
    return "\n".join(out) + "\n"


def names() -> list[str]:
    return sorted(set(BUILTIN) | set(SHAPES) | {p.stem for d in (DIR, BUNDLED) for p in d.glob("*.obj")})


@lru_cache(maxsize=16)
def get(name: str):
    for d in (DIR, BUNDLED):  # file của người dùng, rồi mô hình đóng kèm, thay được mô hình dựng sẵn cùng tên
        if (d / f"{name}.obj").is_file():
            return load_obj(d / f"{name}.obj")
    if name in BUILTIN:
        return quadruped(*BUILTIN[name])
    if name in SHAPES:
        return _join([SHAPES[name]()])
    raise KeyError(name)


def beam_rays(scene: np.ndarray, az_lo: float, az_hi: float, el_lo: float, el_hi: float, rng):
    """Hướng các tia của cảm biến trong cửa sổ góc cho trước. Trả (dirs n×3, ring n)."""
    r = np.linalg.norm(scene[:, :3], axis=1)
    ok = r > 2.0
    if scene.shape[1] >= 5 and ok.sum() > 1000:
        ring = scene[ok, 4].astype(int)
        el = np.arcsin(scene[ok, 2] / r[ok])
        ids = np.unique(ring)
        el_ring = np.array([np.median(el[ring == k]) for k in ids])
        step = 2 * math.pi / max(np.bincount(ring - ring.min()).max(), 360)
        use = (el_ring >= el_lo) & (el_ring <= el_hi)
        az = np.arange(az_lo, az_hi, step)
        if use.sum() * len(az) > MAX_RAYS:
            az = az[:: math.ceil(use.sum() * len(az) / MAX_RAYS)]
        A = (az[None, :] + rng.uniform(0, step, (int(use.sum()), 1))).ravel()  # mỗi vòng quét lệch pha một chút
        E, K = np.repeat(el_ring[use], len(az)), np.repeat(ids[use], len(az))
    else:  # ponytail: không có ring thì mượn hướng của điểm scene; vật trên nền trời sẽ thiếu tia
        A, E = np.arctan2(scene[ok, 1], scene[ok, 0]), np.arcsin(scene[ok, 2] / r[ok])
        m = (np.abs((A - (az_lo + az_hi) / 2 + math.pi) % (2 * math.pi) - math.pi) <= (az_hi - az_lo) / 2) & (E >= el_lo) & (E <= el_hi)
        A, E, K = A[m][:MAX_RAYS], E[m][:MAX_RAYS], np.zeros(int(min(m.sum(), MAX_RAYS)), int)
    return np.column_stack([np.cos(E) * np.cos(A), np.cos(E) * np.sin(A), np.sin(E)]), K


def cast(V: np.ndarray, F: np.ndarray, dirs: np.ndarray, face: bool = False):
    """Khoảng cách từ gốc toạ độ tới giao điểm gần nhất của mỗi tia với lưới tam giác (Möller–Trumbore); inf nếu trượt.
    face=True: trả thêm chỉ số tam giác bị trúng (dùng cho góc tới)."""
    v0, e1, e2 = V[F[:, 0]], V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]
    out, idx = np.full(len(dirs), np.inf), np.zeros(len(dirs), int)
    for i in range(0, len(dirs), 512):  # theo lô để mảng trung gian (tia × tam giác × 3) không quá lớn
        d = dirs[i:i + 512, None, :]
        h = np.cross(d, e2[None])
        a = (e1[None] * h).sum(-1)
        ok = np.abs(a) > 1e-12
        f = np.where(ok, 1.0 / np.where(ok, a, 1.0), 0.0)
        s = -v0[None]                                   # gốc tia là cảm biến (0, 0, 0)
        u = f * (s * h).sum(-1)
        q = np.cross(s, e1[None])
        v = f * (d * q).sum(-1)
        t = f * (e2[None] * q).sum(-1)
        hit = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 0.5)
        T = np.where(hit, t, np.inf)
        idx[i:i + 512] = T.argmin(1)
        out[i:i + 512] = T[np.arange(len(T)), idx[i:i + 512]]
    return (out, idx) if face else out


def surface(name: str, n: int = 400, seed: int = 0) -> np.ndarray:
    """n điểm rải đều theo diện tích trên mặt lưới (gốc ở giữa đáy): hình nhỏ point cloud của mô hình trong Thư viện."""
    V, F = get(name)
    T = V[F]
    area = np.linalg.norm(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]), axis=1)
    rng = np.random.default_rng(seed)
    k = rng.choice(len(F), n, p=area / area.sum())
    u, v = rng.random((2, n))
    flip = u + v > 1
    u, v = np.where(flip, 1 - u, u), np.where(flip, 1 - v, v)
    return T[k, 0] + u[:, None] * (T[k, 1] - T[k, 0]) + v[:, None] * (T[k, 2] - T[k, 0])


def donor(name: str, scene: np.ndarray, x: float, y: float, yaw: float, gz: float, rng, scale: float = 1.0) -> dict:
    """Vật nguồn ảo đặt sẵn tại (x, y), hướng yaw, đứng trên mặt đất cao gz: điểm = chùm tia của scene bắn vào mô hình.
    scale: phóng đều mô hình (mỗi lần đặt một cỡ khác nhau, cùng lớp mà không con nào giống hệt con nào)."""
    V0, F = get(name)
    V0 = V0 * scale
    c, s = math.cos(yaw), math.sin(yaw)
    V = V0 @ np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]]) + [x, y, gz]
    r = np.linalg.norm(V, axis=1)
    az, el = np.arctan2(V[:, 1], V[:, 0]), np.arcsin(V[:, 2] / np.maximum(r, 1e-6))
    mid = math.atan2(y, x)
    daz = (az - mid + math.pi) % (2 * math.pi) - math.pi  # tránh chỗ nối ±180°
    dirs, ring = beam_rays(scene, mid + daz.min() - 0.01, mid + daz.max() + 0.01, el.min() - 0.01, el.max() + 0.01, rng)
    t, tri = cast(V, F, dirs, face=True)
    hit = np.isfinite(t)
    t = t[hit] + rng.normal(0, NOISE_M, int(hit.sum()))
    pts = np.zeros((len(t), scene.shape[1]), np.float32)
    pts[:, :3] = dirs[hit] * t[:, None]
    real = scene[np.linalg.norm(scene[:, :3], axis=1) > 2.0, 3]
    n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])[tri[hit]]
    cos = np.abs((n * dirs[hit]).sum(1)) / np.maximum(np.linalg.norm(n, axis=1), 1e-12)
    # ponytail: phản xạ lấy quanh trung vị của scene, nhân theo góc tới kiểu Lambert (mặt nghiêng so với tia thì tối hơn);
    # 0,4 + 0,6·cos để mép vật không về 0. Hệ số chưa khớp với dữ liệu thật.
    pts[:, 3] = (np.median(real) if len(real) else 1.0) * (0.4 + 0.6 * cos) * rng.uniform(0.85, 1.15, len(t))
    if scene.shape[1] >= 5:
        pts[:, 4] = ring[hit]
    L, W, H = np.ptp(V0, axis=0)
    return {"id": f"mesh:{name}", "group": None, "gz": gz, "pts": pts,
            "box": {"x": float(x), "y": float(y), "z": float(gz + H / 2), "length": float(L), "width": float(W),
                    "height": float(H), "yaw": float(yaw % (2 * math.pi)), "label": CLASS.get(name, name), "mesh": name,
                    **({"scale": round(float(scale), 3)} if scale != 1 else {})}}


def demo():
    rng = np.random.default_rng(0)
    # tia dọc trục x trúng tam giác nằm trong mặt phẳng x = 5; tia lệch hẳn thì trượt
    V, F = np.array([[5.0, -1, -1], [5, 1, -1], [5, 0, 1]]), np.array([[0, 1, 2]])
    t = cast(V, F, np.array([[1.0, 0, 0], [0, 1.0, 0]]))
    assert abs(t[0] - 5) < 1e-9 and np.isinf(t[1])
    # mô hình dựng sẵn đúng kích thước, đứng trên mặt đất (tắt file .obj để kiểm hình dựng sẵn)
    global DIR, BUNDLED
    folders, DIR, BUNDLED = (DIR, BUNDLED), Path("/nonexistent"), Path("/nonexistent")
    get.cache_clear()
    V, F = get("cow")
    assert np.allclose(np.ptp(V, axis=0), BUILTIN["cow"][:3]) and abs(V[:, 2].min()) < 1e-9 and F.max() < len(V)
    # cảm biến 32 vòng giả lập: con bò ở 12 m nhận điểm nằm trong hộp của nó, gần lại thì nhiều điểm hơn
    el = np.radians(np.linspace(-30, 10, 32))
    az = np.linspace(-math.pi, math.pi, 1080, endpoint=False)
    E, A = np.meshgrid(el, az, indexing="ij")
    scene = np.column_stack([(20 * np.cos(E) * np.cos(A)).ravel(), (20 * np.cos(E) * np.sin(A)).ravel(), (20 * np.sin(E)).ravel(),
                             np.ones(E.size), np.repeat(np.arange(32), 1080)]).astype(np.float32)
    far, near = donor("cow", scene, 12.0, 0.0, 1.0, -1.8, rng), donor("cow", scene, 6.0, 0.0, 1.0, -1.8, rng)
    b, p = far["box"], far["pts"]
    assert 20 < len(p) < len(near["pts"]) and p.shape[1] == 5
    assert np.all(np.abs(p[:, 2] - b["z"]) <= b["height"] / 2 + 0.05) and np.all(np.hypot(p[:, 0] - 12, p[:, 1]) < 1.4)
    for k in ("dog", "goat", "deer"):
        assert np.allclose(np.ptp(get(k)[0], axis=0), BUILTIN[k][:3])
    # vật rơi, xe hàng rong, xe máy chở hàng: đứng trên mặt đất, giữa vật ở gốc, cỡ đúng như ghi; kiện hàng rộng hơn thân xe máy
    size = {k: np.ptp(get(k)[0], axis=0).round(2).tolist() for k in SHAPES}
    assert size["tire"][2] == 0.22 and size["cargo_box"] == [0.6, 0.5, 0.45] and size["branch"][0] == 3.0
    assert size["vendor_cart"] == [2.1, 1.1, 1.9] and size["motorcycle_cargo"] == [2.05, 1.4, 1.85]
    assert size["motorcycle_long"][0] == 5.0 and size["wedding_tent"] == [5.0, 3.2, 2.7] and size["sand_pile"] == [2.6, 2.53, 0.9], size
    assert all(1.7 < size[k][2] < 2.3 for k in ("tricycle_cargo", "cyclo", "street_stall")), size
    for k in ("motorcycle_long", "tricycle_cargo", "cyclo", "street_stall", "wedding_tent", "sand_pile"):
        d = donor(k, scene, 12.0, 0.0, 0.7, -1.8, rng)
        assert len(d["pts"]) > 20 and d["box"]["label"] == CLASS.get(k, k), k
    for k in SHAPES:
        V, F = get(k)
        assert abs(V[:, 2].min()) < 1e-9 and np.allclose(V[:, :2].min(0), -V[:, :2].max(0)) and F.max() < len(V)
    box = donor("cargo_box", scene, 8.0, 0.0, 0.0, -1.8, rng)
    assert len(box["pts"]) and np.all(np.abs(box["pts"][:, 0] - 8) < 0.5)
    # phóng to 1,2 lần: hộp lớn theo, nhãn là lớp gộp của mô hình
    big = donor("motorcycle_cargo", scene, 8.0, 0.0, 0.0, -1.8, rng, scale=1.2)["box"]
    assert abs(big["height"] - 1.85 * 1.2) < 1e-6 and big["label"] == "motorcycle" and big["scale"] == 1.2
    s = surface("cargo_box", 300)
    assert s.shape == (300, 3) and s[:, 2].min() >= -1e-9 and s[:, 2].max() <= 0.45 + 1e-9
    # mô hình GLB xuất sẵn (meshes/*.obj): đứng trên mặt đất, giữa vật ở gốc, đủ nhẹ để chiếu tia, nhận được điểm
    (DIR, BUNDLED), _ = folders, get.cache_clear()
    for k in sorted({p.stem for d in folders for p in d.glob("*.obj")}):
        V, F = get(k)
        assert abs(V[:, 2].min()) < 1e-6 and np.allclose(V[:, :2].min(0), -V[:, :2].max(0), atol=1e-3) and F.max() < len(V) and len(F) <= 3000, k
    if (BUNDLED / "buffalo.obj").is_file():
        assert len(donor("buffalo", scene, 10.0, 0.0, 0.5, -1.8, rng)["pts"]) > 20
    # nhập .obj: chỉ giữ v và f; file bẩn bị từ chối
    cube = "mtllib x.mtl\no c\n" + "".join(f"v {x} {y} {z}\n" for x in (0, 1) for y in (0, 1) for z in (0, 1)) + "usemtl m\nf 1 2 4 3\nf 5/1 6/1 8/1\n"
    clean = clean_obj(cube)
    assert clean.count("\nv ") + clean.startswith("v ") == 8 and "mtl" not in clean and clean.count("f ") == 2
    for bad in ("v 0 0 0\n", "v 0 0 nan\nv 1 1 1\nv 0 1 0\nf 1 2 3\n", "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 9\n", "v 0 0 0\nv 90 0 0\nv 0 1 0\nf 1 2 3\n"):
        try:
            clean_obj(bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    print("OK")


if __name__ == "__main__":
    demo()
