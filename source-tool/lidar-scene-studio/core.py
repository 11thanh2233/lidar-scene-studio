"""core.py — phần dùng chung: đọc/ghi dataset, hình học cuboid, mặt đất, vùng lái được, z-buffer.

Quy ước (đúng cho cả VF lẫn hệ cảm biến LIDAR_TOP của nuScenes):
  - hệ cảm biến tay phải, z hướng lên, gốc tại LiDAR (mặt đường có z < 0);
  - hộp = {x, y, z (tâm), length (dọc theo yaw), width, height, yaw (rad, ngược chiều kim đồng hồ quanh z), label};
    tuỳ chọn pitch, roll (rad, chỉ có khi xe nghiêng theo dốc): R = Rz(yaw)·Ry(pitch)·Rx(roll), pitch > 0 = chúi mũi;
  - dataset.json = {"frames": {id: {"bin": đường dẫn, "dim": số float mỗi điểm, "boxes": [...], ...}}}.
Chỉ cần numpy + scipy.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import numpy as np
try:
    from scipy import ndimage
except ImportError:  # bản web (Pyodide) không tải scipy vì nặng: dùng 5 hàm tương đương viết bằng numpy
    import nd as ndimage

VERSION = "0.1"
MIN_PTS = 5          # số điểm tối thiểu của một vật (OpenPCDet filter_by_min_points)
OBST_H = (0.3, 2.5)  # điểm cao hơn mặt đất trong dải này (m) được coi là vật cản
CURB_M = 0.08       # không bản đồ, không lidarseg: bậc mặt đất lớn hơn mức này giữa hai ô 0,5 m liền nhau = bờ vỉa hè
# Xe thu dữ liệu: cả VF lẫn nuScenes đều có trục dọc xe là y. Bộ tiến theo x thì ground() xoay lại (Ground.ego).
EGO = dict(x=0.0, y=0.0, z=-1.0, length=5.0, width=2.2, height=2.0, yaw=math.pi / 2, label="ego")


# ---------------------------------------------------------------- dataset IO
def load_ds(path) -> dict:
    path = Path(path)
    ds = json.loads(path.read_text(encoding="utf-8"))
    ds["_root"] = path.resolve().parent
    return ds


def save_ds(ds: dict, path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if ds.get("map_root"):
        ds = dict(ds, map_root=str(_abs(ds, ds["map_root"])) if "_root" in ds else ds["map_root"])
    path.write_text(json.dumps({k: v for k, v in ds.items() if k != "_root"}, ensure_ascii=False, indent=1))


def _abs(ds, p) -> Path:
    p = Path(p)
    return p if p.is_absolute() else ds["_root"] / p


READERS = {}  # tiền tố "tên:" của đường dẫn -> hàm(phần còn lại, frame) trả mảng N×dim. Bản web đăng ký "web:" để đọc PCD, file trong zip.
GROUND_READERS = {}


def read_pts(ds, fr, key="bin") -> np.ndarray:
    """Đọc point cloud float32, giữ nguyên mọi cột (nuScenes: x,y,z,intensity,ring)."""
    scheme, _, rest = str(fr[key]).partition(":")
    if scheme in READERS:
        return READERS[scheme](rest, fr)
    dim = fr.get("dim" if key == "bin" else "parent_dim", 4)
    return np.fromfile(_abs(ds, fr[key]), np.float32).reshape(-1, dim)


def read_seg(ds, fr, key="seg"):
    """Nhãn lidarseg từng điểm (uint8) nếu có, không thì None."""
    return np.fromfile(_abs(ds, fr[key]), np.uint8) if fr.get(key) else None


def sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# ---------------------------------------------------------------- hình học hộp
def wrap(yaw: float) -> float:
    return yaw % (2 * math.pi)


def to_local(xy: np.ndarray, b: dict) -> np.ndarray:
    c, s = math.cos(b["yaw"]), math.sin(b["yaw"])
    d = xy - (b["x"], b["y"])
    return np.stack([d[:, 0] * c + d[:, 1] * s, -d[:, 0] * s + d[:, 1] * c], 1)


def box_R(b: dict) -> np.ndarray:
    """Ma trận quay hộp (cột = trục dọc, ngang, đứng của hộp trong hệ cảm biến)."""
    cy, sy = math.cos(b["yaw"]), math.sin(b["yaw"])
    cp, sp = math.cos(b.get("pitch", 0.0)), math.sin(b.get("pitch", 0.0))
    cr, sr = math.cos(b.get("roll", 0.0)), math.sin(b.get("roll", 0.0))
    return (np.array([[cy, -sy, 0], [sy, cy, 0], [0, 0, 1]]) @ np.array([[cp, 0, sp], [0, 1, 0], [-sp, 0, cp]])
            @ np.array([[1, 0, 0], [0, cr, -sr], [0, sr, cr]]))


def in_box(pts: np.ndarray, b: dict, margin: float = 0.0) -> np.ndarray:
    if b.get("pitch") or b.get("roll"):
        loc = (pts[:, :3] - (b["x"], b["y"], b["z"])) @ box_R(b)
        return (np.abs(loc) <= np.array([b["length"], b["width"], b["height"]]) / 2 + margin).all(1)
    # lọc thô theo hình vuông bao hộp trước rồi mới xoay: hộp nhỏ so với cả đám mây nên rẻ hơn ~10 lần
    rad = math.hypot(b["length"] / 2 + margin, b["width"] / 2 + margin)
    out = ((np.abs(pts[:, 0] - b["x"]) <= rad) & (np.abs(pts[:, 1] - b["y"]) <= rad)
           & (np.abs(pts[:, 2] - b["z"]) <= b["height"] / 2 + margin))
    idx = np.flatnonzero(out)
    loc = to_local(pts[idx, :2], b)
    out[idx] = (np.abs(loc[:, 0]) <= b["length"] / 2 + margin) & (np.abs(loc[:, 1]) <= b["width"] / 2 + margin)
    return out


def vis_level(pts: np.ndarray, b: dict) -> int:
    """Mức lộ 1–4 (0–40, 40–60, 60–80, 80–100%) như visibility của nuScenes. Hộp không ghi "vis" thì ước lượng từ scan:
    trong các tia đi qua hộp, tia nào dừng lại trước khi tới hộp là bị vật khác chặn.

    ponytail: tia không phản hồi không có trong scan nên không đếm được; nuScenes đo mức lộ trên camera, ở đây trên LiDAR.
    """
    if "vis" in b:
        return b["vis"]
    c, rad = np.array([b["x"], b["y"], b["z"]]), math.hypot(b["length"], b["width"]) / 2
    d = max(math.hypot(b["x"], b["y"]), 1e-6)
    along, side = pts[:, 0] * c[0] + pts[:, 1] * c[1], pts[:, 0] * c[1] - pts[:, 1] * c[0]
    if d > rad:   # lọc thô theo phương vị trước khi xoay
        pts = pts[(along > 0) & (np.abs(side) * math.sqrt(d * d - rad * rad) <= along * rad)]
    p = pts[:, :3].astype(np.float64)
    p = p[np.linalg.norm(p, axis=1) > 1.0]   # tia rỗng của nuScenes nằm sát gốc toạ độ
    R = box_R(b)
    o, v = -c @ R, p @ R   # điểm đo nằm ở t = 1 trên tia
    half = np.array([b["length"], b["width"], b["height"] - 0.2]) / 2   # bớt 0,1 m ở đáy: tia chạm mặt đường sát vật không phải bị che
    with np.errstate(divide="ignore", invalid="ignore"):
        t1, t2 = (-half - o) / v, (half - o) / v
    enter, leave = np.minimum(t1, t2).max(1), np.maximum(t1, t2).min(1)
    hit = (enter <= leave) & (enter > 0)
    if not hit.any():
        return 1
    seen = float(((enter[hit] - 1) * np.linalg.norm(p[hit], axis=1) <= 0.3).mean())
    return 1 + (seen >= 0.4) + (seen >= 0.6) + (seen >= 0.8)


def footprint_box(b: dict) -> dict:
    """Yaw-aligned envelope of the complete tilted cuboid on the ground."""
    if not (b.get("pitch") or b.get("roll")):
        return b
    yaw_only = box_R(dict(b,pitch=0.,roll=0.))
    local = yaw_only.T @ box_R(b)
    length,width = np.abs(local[:2]) @ [b["length"],b["width"],b["height"]]
    return dict(b,length=float(length),width=float(width),pitch=0.,roll=0.)


def corners(b: dict, margin: float = 0.0) -> np.ndarray:
    b = footprint_box(b)
    c, s = math.cos(b["yaw"]), math.sin(b["yaw"])
    hl, hw = b["length"] / 2 + margin, b["width"] / 2 + margin
    loc = np.array([[hl, hw], [-hl, hw], [-hl, -hw], [hl, -hw]])
    return loc @ np.array([[c, s], [-s, c]]) + (b["x"], b["y"])


def bev_overlap(a: dict, b: dict, margin: float = 0.0) -> bool:
    """Hai hình chữ nhật xoay có giao nhau trên BEV không (định lý trục tách). margin = khe hở tối thiểu."""
    a,b = footprint_box(a),footprint_box(b)
    if math.hypot(a["x"] - b["x"], a["y"] - b["y"]) > (math.hypot(a["length"], a["width"])
                                                      + math.hypot(b["length"], b["width"])) / 2 + margin:
        return False
    A, B = corners(a, margin / 2), corners(b, margin / 2)
    for P in (A, B):
        for i in range(2):
            e = P[i + 1] - P[i]
            n = np.array([-e[1], e[0]])
            pa, pb = A @ n, B @ n
            if pa.max() <= pb.min() or pb.max() <= pa.min():
                return False
    return True


def rng_m(b: dict) -> float:
    return math.hypot(b["x"], b["y"])


def recount(pts: np.ndarray, boxes: list[dict]):
    """Đếm lại điểm trong từng hộp. Trả (hộp còn ≥ 1 điểm, hộp bị bỏ vì 0 điểm).

    nuScenes chỉ gán nhãn vật có ≥ 1 điểm, nên hộp 0 điểm là nhãn ma: bỏ và ghi lại.
    """
    keep, dropped = [], []
    for b in boxes:
        b = dict(b, n_pts=int(in_box(pts, b).sum()))
        (keep if b["n_pts"] else dropped).append(b)
    return keep, dropped


# ---------------------------------------------------------------- mặt đất + vùng lái được
class Ground:
    """Lưới BEV của một scene: độ cao mặt đất, ô có vật cản, ô lái được.

    Độ cao mặt đất: phân vị 10 của z trong ô 2 m (theo ground_grid của Day 13), bỏ điểm nằm trong hộp đã gán.
    Vùng lái được:
      - có lidarseg (nuScenes): ô chứa điểm nhãn 24 flat.driveable_surface;
      - không có: xem ghi chú ponytail bên dưới.
    """

    ego = EGO   # hộp xe mang cảm biến; ground() đổi hướng theo "forward" của bộ dữ liệu

    def __init__(self, pts, boxes=(), seg=None, r=60.0, drop_box_points=False, close=5, masks=None):
        xyz = pts[:, :3].astype(np.float64)
        inb = np.zeros(len(xyz), bool)
        for b in boxes:
            inb |= in_box(xyz, b, 0.2)
        self.r, self.gc, self.c = r, 2.0, 1.0
        self.lane = None   # hàm (x, y) -> hướng làn, do ground() gắn vào khi có bản đồ
        self.exact = None  # hàm (điểm, ped) -> nằm trong vùng lái được theo đa giác bản đồ, do ground() gắn vào
        # nuScenes ghi tia không phản hồi thành điểm sát gốc toạ độ: bỏ mọi điểm cách cảm biến < 1 m
        inr = (np.abs(xyz[:, :2]).max(1) < r) & (np.linalg.norm(xyz, axis=1) > 1.0)

        n = int(2 * r / self.gc)
        use = inr & ~inb & (xyz[:, 2] < 0)
        # Có lidarseg: chỉ lấy điểm nhãn flat.* (24–27) nên tin được từng ô, kể cả dốc và vỉa hè cao.
        min_cnt, q, tol = (3, 0.03, 0.4)
        if seg is not None:
            use &= (seg >= 24) & (seg <= 27)
            min_cnt, q, tol = (1, 0.5, 3.0)
        ij = ((xyz[use, :2] + r) / self.gc).astype(int)
        key, z = ij[:, 0] * n + ij[:, 1], xyz[use, 2]
        o = np.lexsort((z, key))
        key, z = key[o], z[o]
        u, start, cnt = np.unique(key, return_index=True, return_counts=True)
        g = np.full(n * n, np.nan)
        ok = cnt >= min_cnt
        g[u[ok]] = z[start[ok] + (cnt[ok] * q).astype(int)]  # không có seg: phân vị 3 = điểm thấp nhất của ô, bỏ nhiễu
        g = g.reshape(n, n)
        # Ở phố đông, rất nhiều ô chỉ thấy xe/tường nên "điểm thấp nhất" không phải mặt đường.
        # RANSAC một mặt phẳng qua các ô (đường thì phẳng và chiếm đa số), chỉ tin ô lệch mặt phẳng < 0,4 m.
        ax = (np.arange(n) + 0.5) * self.gc - r
        X, Y = np.meshgrid(ax, ax, indexing="ij")
        v = ~np.isnan(g)
        P = np.stack([X[v], Y[v], np.ones(v.sum())], 1)
        zc = g[v]
        rs = np.random.default_rng(0)
        best, plane = -1, np.array([0.0, 0.0, np.nanmedian(g)])
        for tri in rs.integers(0, len(zc), (200, 3)) if len(zc) >= 3 else ():
            try:
                abc = np.linalg.solve(P[tri], zc[tri])
            except np.linalg.LinAlgError:
                continue
            if abs(abc[0]) > 0.1 or abs(abc[1]) > 0.1 or not -3.5 < abc[2] < -0.8:  # dốc ≤ 10%, LiDAR cao 0,8–3,5 m
                continue
            score = (np.abs(P @ abc - zc) < 0.15).sum()
            if score > best:
                best, plane = score, abc
        self.plane = plane
        base = plane[0] * X + plane[1] * Y + plane[2]
        res = np.where(np.abs(g - base) < tol, g - base, np.nan)  # phần lồi lõm so với mặt phẳng
        for _ in range(4):  # lấp ô trống bằng trung bình lân cận, xa hơn thì dùng mặt phẳng
            hole = np.isnan(res)
            num = ndimage.uniform_filter(np.where(hole, 0.0, res), 3, mode="nearest")
            den = ndimage.uniform_filter((~hole).astype(float), 3, mode="nearest")
            res = np.where(hole & (den > 0.1), num / np.maximum(den, 0.1), res)  # 0.1 < 1/9: tránh sai số float
        self.g = base + np.nan_to_num(res)

        m = int(2 * r / self.c)
        h = xyz[:, 2] - self.z(xyz[:, 0], xyz[:, 1])
        self.h = h

        def cells(mask):
            ix = ((xyz[mask, :2] + r) / self.c).astype(int)
            return np.bincount(ix[:, 0] * m + ix[:, 1], minlength=m * m).reshape(m, m)

        skip = inb if drop_box_points else np.zeros(len(xyz), bool)
        self.obst = cells(inr & (h > OBST_H[0]) & (h < OBST_H[1]) & ~skip) >= 2
        k = np.ones((close, close), bool)  # closing nối các vòng quét thưa ở xa, không nối qua bóng che dài

        # LiDAR 32 tia: ngoài ~20 m hai vòng quét trên mặt đường cách nhau > 5 m nên closing theo ô không nối nổi.
        # Nối theo TIA: trên cùng phương vị (bin 1°), đoạn giữa hai lần chạm mặt đường liên tiếp là mặt đường nếu
        # trong đoạn đó không có điểm nào khác loại (vỉa hè, xe, tường). Khoảng nối tối đa tăng theo khoảng cách.
        ax = (np.arange(m) + 0.5) * self.c - r
        cx, cy = np.meshgrid(ax, ax, indexing="ij")
        c_az = (np.degrees(np.arctan2(cy, cx)) % 360).astype(int) % 360
        c_r = np.minimum(np.hypot(cx, cy).astype(int), int(r) - 1)
        p_az = (np.degrees(np.arctan2(xyz[:, 1], xyz[:, 0])) % 360).astype(int) % 360
        p_r = np.hypot(xyz[:, 0], xyz[:, 1]).astype(int)
        low = inr & (p_r < int(r)) & (h < OBST_H[1]) & ~skip

        def surface(good):
            grid = np.zeros((360, int(r)), bool)
            block = np.zeros_like(grid)
            grid[p_az[low & good], p_r[low & good]] = True
            block[p_az[low & ~good], p_r[low & ~good]] = True
            fill = grid.copy()
            for a in range(360):
                hit = np.flatnonzero(grid[a])
                for i0, i1 in zip(hit[:-1], hit[1:]):
                    if 1 < i1 - i0 <= max(4, 0.6 * i1) and not block[a, i0 + 1:i1].any():
                        fill[a, i0:i1] = True
            return (ndimage.binary_closing(cells(inr & good & low) >= 1, k) | fill[c_az, c_r]) & ~self.obst

        if masks is not None:
            # Có bản đồ (maps.py): lớp drivable_area cho biết đâu là đường mà không cần tia LiDAR chạm tới.
            self.road, self.walk = masks[0] & ~self.obst, masks[1] & ~self.obst
        elif seg is not None:
            self.road = surface(seg == 24)
            self.walk = surface(np.isin(seg, (24, 26)))  # 26 = flat.sidewalk
        else:
            # ponytail: không có bản đồ / lidarseg thì "lái được" = mặt phẳng trống, đã quan sát, nối liền với xe ego.
            # Không phân biệt được lòng đường với vỉa hè hay sân thông với đường. Nâng cấp: lidarseg nhãn 24
            # hoặc lớp drivable_area của nuScenes map expansion.
            flat = surface(np.abs(h) <= 0.15)
            self.walk = flat
            ego = np.hypot(cx, cy) < 3.5
            # Bờ vỉa hè: lưới mặt đất 2 m bám theo cả vỉa hè nên h không tách được, phải tìm BẬC. Ô 0,5 m lấy
            # phân vị 30 của z các điểm sát đất (≥ 3 điểm); hai ô liền nhau chênh > CURB_M là bậc (mặt đường dốc
            # ≤ ~10%, tức ≤ 5 cm trên 0,5 m). Vùng đường loang từ xe không được đi qua ô có bậc.
            # ponytail: bờ vỉa hè có chỗ hở (lối xe vào, chỗ không quét tới) thì vẫn loang qua; verify.py đo được.
            nf = 2 * m
            sel = inr & (np.abs(h) < 0.3) & ~inb
            fi = ((xyz[sel, :2] + r) / (self.c / 2)).astype(int)
            k = fi[:, 0] * nf + fi[:, 1]
            o = np.lexsort((xyz[sel, 2], k))
            k, z = k[o], xyz[sel, 2][o]
            u, st, cnt = np.unique(k, return_index=True, return_counts=True)
            zc = np.full(nf * nf, np.nan)
            zc[u[cnt >= 3]] = z[st[cnt >= 3] + (cnt[cnt >= 3] * 0.3).astype(int)]
            zc = zc.reshape(nf, nf)
            curb = np.zeros((nf, nf), bool)
            with np.errstate(invalid="ignore"):
                dx, dy = np.abs(np.diff(zc, axis=0)) > CURB_M, np.abs(np.diff(zc, axis=1)) > CURB_M
            curb[1:] |= dx
            curb[:-1] |= dx
            curb[:, 1:] |= dy
            curb[:, :-1] |= dy
            curb = curb.reshape(m, 2, m, 2).any((1, 3))  # lưới 0,5 m -> lưới 1 m của road
            lab, _ = ndimage.label((flat & ~curb) | ego)
            self.road = (lab == lab[m // 2, m // 2]) & ~ego

    def z(self, x, y):
        """Độ cao mặt đất tại (x, y), nội suy song tuyến tính."""
        q = np.stack([(np.atleast_1d(x) + self.r) / self.gc - 0.5, (np.atleast_1d(y) + self.r) / self.gc - 0.5])
        out = ndimage.map_coordinates(self.g, q, order=1, mode="nearest")
        return out if np.ndim(x) else float(out[0])

    def _lookup(self, grid, xy):
        ij = ((xy + self.r) / self.c).astype(int)
        ok = np.all((ij >= 0) & (ij < grid.shape[0]), 1)
        out = np.zeros(len(xy), bool)
        out[ok] = grid[ij[ok, 0], ij[ok, 1]]
        return out

    def on_road(self, b: dict) -> bool:
        """Cả 9 điểm mẫu của đáy hộp (4 góc, 4 trung điểm cạnh, tâm) nằm trên ô hợp lệ.

        Người đi bộ được đứng trên vỉa hè (walk); phương tiện phải ở vùng lái được (road).
        """
        c = corners(b)
        samples = np.vstack([c, (c + np.roll(c, 1, 0)) / 2, [[b["x"], b["y"]]]])
        if self.exact is not None:  # có bản đồ: tra đa giác chính xác, chỉ dùng lưới cho vật cản
            ped = b["label"].lower().startswith("ped")
            return bool((self.exact(samples, ped) & ~self._lookup(self.obst, samples)).all())
        return bool(self._lookup(self.walk if b["label"].lower().startswith("ped") else self.road, samples).all())


META_KEYS = ("map_root", "forward")   # trường cấp dataset phải đi theo mọi dataset dẫn xuất
FRAME_KEYS = ("pose", "location", "ts")  # trường cấp frame phải đi theo mọi frame dẫn xuất


VEHICLES = {"car", "truck", "bus", "trailer", "construction_vehicle", "motorcycle", "bicycle", "tricycle_cargo", "cyclo"}
WRONG_WAY = math.radians(126)  # lệch hướng làn quá mức này thì coi là ngược chiều


def ground(ds, fr, pts, boxes, parent=False, use_map=True, **kw) -> "Ground":
    """Dựng Ground với mọi nguồn có sẵn của frame: lidarseg (seg) và bản đồ (pose + location + map_root)."""
    if use_map and ds.get("adapter") in GROUND_READERS:
        return GROUND_READERS[ds["adapter"]](fr, pts, boxes, **kw)
    has_map = use_map and ds.get("map_root") and fr.get("pose")
    masks = None
    if has_map:
        import maps
        root = str(_abs(ds, ds["map_root"]))
        masks = maps.masks(root, fr["location"], fr["pose"])
    g = Ground(pts, boxes, read_seg(ds, fr, "parent_seg" if parent else "seg"), masks=masks, **kw)
    if ds.get("forward") in ("x", "-x"):
        g.ego = dict(EGO, yaw=0.0)
    if has_map:
        g.lane = lambda x, y: maps.lane_yaw(root, fr["location"], fr["pose"], x, y)
        g.exact = lambda xy, ped: maps.contains(root, fr["location"], fr["pose"], xy, ped)
    return g


def wrong_way(g: "Ground", b: dict) -> bool:
    """Phương tiện nằm trong một làn nhưng quay ngược chiều làn đó. Không có bản đồ thì luôn False."""
    if g.lane is None or b["label"].lower() not in VEHICLES:
        return False
    ly = g.lane(b["x"], b["y"])
    return ly is not None and abs((b["yaw"] - ly + math.pi) % (2 * math.pi) - math.pi) > WRONG_WAY


# ---------------------------------------------------------------- z-buffer hai chiều
AZ_DEG, EL_DEG = 0.4, 0.5


def _pix(pts):
    r = np.linalg.norm(pts[:, :3], axis=1)
    az = np.degrees(np.arctan2(pts[:, 1], pts[:, 0]))
    el = np.degrees(np.arcsin(np.clip(pts[:, 2] / np.maximum(r, 1e-6), -1, 1)))
    return (np.floor((el + 90) / EL_DEG).astype(int), np.floor(az / AZ_DEG).astype(int) % int(360 / AZ_DEG), r)


def occlude(scene: np.ndarray, obj: np.ndarray, eps: float = 0.3, close: int = 5):
    """Che khuất hai chiều trên ảnh cầu (range image).

    Trả (keep_scene, keep_obj):
      - keep_obj = False với điểm của vật nằm SAU một điểm scene gần hơn trong cùng pixel (vật bị che);
      - keep_scene = False với điểm scene nằm SAU bóng của vật (bóng che: "vùng sau vật che là chưa quan sát được").
    """
    shape = (int(180 / EL_DEG), int(360 / AZ_DEG))
    rs, cs, ds_ = _pix(scene)
    ro, co, do = _pix(obj)
    if not len(obj):
        return np.ones(len(scene), bool), np.zeros(0, bool)
    # Chỉ tính trên ô cửa sổ quanh vật (rộng thêm 4 pixel mỗi phía: closing 5×5 và lọc min 5×5 mỗi cái với tới 2 pixel).
    # Ngoài cửa sổ không có bóng nên kết quả y như tính cả ảnh, mà ảnh cả cảnh lớn gấp cả trăm lần cửa sổ.
    r0, r1 = max(int(ro.min()) - 4, 0), min(int(ro.max()) + 5, shape[0])
    c0, c1 = max(int(co.min()) - 4, 0), min(int(co.max()) + 5, shape[1])
    win = np.flatnonzero((rs >= r0) & (rs < r1) & (cs >= c0) & (cs < c1))
    rw, cw, dw = rs[win] - r0, cs[win] - c0, ds_[win]
    depth_s = np.full((r1 - r0, c1 - c0), np.inf)
    real = dw > 1.0  # tia rỗng sát gốc toạ độ không che được gì
    np.minimum.at(depth_s, (rw[real], cw[real]), dw[real])
    depth_o = np.full((r1 - r0, c1 - c0), np.inf)
    np.minimum.at(depth_o, (ro - r0, co - c0), do)
    keep_obj = do <= depth_s[ro - r0, co - c0] + eps
    # ponytail: lấp bóng bằng closing 5×5 pixel, không xử lý chỗ nối ±180°. Có ring index thì nên dùng hàng = ring.
    # close = cỡ ô lấp bóng; 1 = không lấp: tia nào không trúng vật thì đi qua (khe giữa hai lượt quét, gầm xe, mép vật)
    sil = ndimage.binary_closing(np.isfinite(depth_o), np.ones((close, close), bool)) if close > 1 else np.isfinite(depth_o)
    near = ndimage.minimum_filter(depth_o, size=5)
    keep_scene = np.ones(len(scene), bool)
    keep_scene[win] = ~(sil[rw, cw] & (dw > near[rw, cw] + eps))
    return keep_scene, keep_obj


# ---------------------------------------------------------------- thống kê
def wilson(k: int, n: int, z: float = 1.96):
    """Khoảng tin cậy Wilson 95% cho tỉ lệ k/n."""
    if n == 0:
        return 0.0, 1.0
    p, d = k / n, 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def rate(k: int, n: int) -> str:
    lo, hi = wilson(k, n)
    return f"{k}/{n} = {100 * k / max(n, 1):.0f}% (Wilson 95%: {100 * lo:.0f}–{100 * hi:.0f}%)"
