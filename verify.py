"""verify.py — độ chính xác của tool KHI KHÔNG CÓ BẢN ĐỒ (bản web, bộ VF), chấm bằng đáp án độc lập của nuScenes.

Mục 3 của README đo khi có bản đồ; khi đó bộ sinh và checker cùng tra một bản đồ nên E2 tự chấm cho mình.
Bản web và bộ VF không có bản đồ: "vùng lái được" và "độ cao mặt đất" là ước lượng từ chính point cloud.
Ở đây chạy tool như thế trên nuScenes rồi chấm bằng thứ tool không dùng:
  bản đồ   drivable_area của map expansion, tra đa giác cho 9 điểm đáy hộp (maps.contains); mép ±0,5 m là vùng xám
  lidarseg nhãn từng điểm của người gán: độ cao mặt đất thật = trung vị z của điểm flat.* (24–27) quanh đó

Hai chế độ của tool:
  geom  không bản đồ, không lidarseg: đúng như bản web và bộ VF
  seg   không bản đồ, có lidarseg: bản local trên nuScenes khi chưa tải map expansion

Ba phép đo:
  1. on_road tại chỗ ngẫu nhiên trống vật cản: đường thật được cho qua bao nhiêu, ngoài đường bị chặn bao nhiêu
  2. sai số độ cao mặt đất theo khoảng cách, và số vật đặt ĐÚNG mà vẫn bị E3 (báo nhầm)
  3. B0 và P1 sinh ở từng chế độ: tỉ lệ scene hợp lệ theo checker, đặt cạnh tỉ lệ theo đáp án độc lập;
     cộng bẫy mới "dời xe lên mặt phẳng không phải đường" (vỉa hè, bãi, cỏ theo lidarseg)

  python3 -I verify.py --root ../nuscenes-mini --map-root ../nuscenes-maps --out out_verify
  python3 -I verify.py --root C:/data/nuscenes --map-root C:/data/nuscenes/maps --out out_verify --every 1
--root cần có lidarseg (giải nén cùng thư mục hoặc chỉ bằng --seg-root). Mặc định lấy 1/4 số frame (~100).
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # để chạy được với python3 -I

import argparse
import json
import math
import time
from collections import Counter

import numpy as np
from scipy.spatial import cKDTree

import adapters
import insert
import maps
import validate
from core import EGO, VEHICLES, Ground, bev_overlap, corners, in_box, load_ds, read_pts, read_seg, save_ds, wilson

FLAT, NOT_ROAD = (24, 25, 26, 27), (25, 26, 27)  # flat.driveable_surface, other, sidewalk, terrain
CAR = dict(length=4.5, width=1.8, height=1.6, label="car")
EDGE = 0.5          # bản đồ lệch mép cỡ này: chỗ chờm mép không tính đúng/sai
BINS = ((0, 20), (20, 40))


def pct(k: int, n: int) -> dict:
    lo, hi = wilson(k, n)
    return {"k": int(k), "n": int(n), "ci95": [round(lo, 3), round(hi, 3)]}


def fmt(p: dict) -> str:
    return f"{100 * p['k'] / p['n']:.0f}% ({p['k']}/{p['n']}, 95%: {100 * p['ci95'][0]:.0f}–{100 * p['ci95'][1]:.0f}%)" if p["n"] else "– (0)"


def samples(b: dict, margin: float = 0.0) -> np.ndarray:
    """9 điểm đáy hộp như Ground.on_road: 4 góc, 4 trung điểm cạnh, tâm."""
    c = corners(b, margin)
    return np.vstack([c, (c + np.roll(c, 1, 0)) / 2, [[b["x"], b["y"]]]])


def map_road(map_root: str, fr: dict, b: dict):
    """True = cả đáy hộp (nới 0,5 m) trên đường; False = cả đáy hộp (nới 0,5 m) ngoài đường; None = chờm mép."""
    inside = maps.contains(map_root, fr["location"], fr["pose"], samples(b, EDGE), False)
    return True if inside.all() else (False if not inside.any() else None)


class Seg:
    """Đáp án từ lidarseg của một frame: mặt đất thật, loại mặt phẳng, vật cản."""

    def __init__(self, pts: np.ndarray, seg: np.ndarray):
        flat = np.isin(seg, FLAT) & (np.linalg.norm(pts[:, :3], axis=1) > 1.0)
        self.xyz, self.lab = pts[flat, :3], seg[flat]
        self.tree = cKDTree(self.xyz[:, :2])
        self.obst = pts[~np.isin(seg, (0, 31, *FLAT)), :3]  # mọi thứ không phải mặt phẳng, nhiễu (0), xe ego (31)

    def ground_z(self, x: float, y: float, r: float = 0.75):
        idx = self.tree.query_ball_point((x, y), r)
        return float(np.median(self.xyz[idx, 2])) if len(idx) >= 5 else None

    def free(self, b: dict) -> bool:
        gz = self.ground_z(b["x"], b["y"], 1.5)
        return in_box(self.obst, dict(b, z=(-1.8 if gz is None else gz) + b["height"] / 2), 0.2).sum() <= 3

    def not_road(self, b: dict) -> bool:
        """Cả 9 điểm đáy hộp đều có điểm mặt phẳng trong 1 m, và đều là loại không phải đường."""
        d, i = self.tree.query(samples(b), distance_upper_bound=1.0)
        return bool(np.isfinite(d).all() and np.isin(self.lab[i], NOT_ROAD).all())


def strip(ds: dict, mode: str) -> dict:
    """Bản sao dataset đúng điều kiện của chế độ: không bản đồ; geom còn bỏ cả lidarseg."""
    keep = lambda fr: {k: v for k, v in fr.items() if not (mode == "geom" and k == "seg")}
    return {**{k: v for k, v in ds.items() if k != "map_root"}, "frames": {f: keep(fr) for f, fr in ds["frames"].items()}}


# ---------------------------------------------------------------- 1 + 2: chỗ ngẫu nhiên
def probe(ds, map_root: str, n: int, seed: int) -> dict:
    rng = np.random.default_rng(seed)
    road, zerr = Counter(), {m: [] for m in ("geom", "seg")}
    for fr in ds["frames"].values():
        pts, seg = read_pts(ds, fr), read_seg(ds, fr)
        oracle = Seg(pts, seg)
        tools = {"geom": Ground(pts, fr["boxes"]), "seg": Ground(pts, fr["boxes"], seg=seg)}
        grp = "parking" if fr.get("desc", "").lower().startswith("parking lot") else "street"
        for _ in range(n):
            x, y = rng.uniform(-40, 40, 2)
            b = dict(CAR, x=float(x), y=float(y), z=-1.0, yaw=float(rng.uniform(0, 2 * math.pi)))
            if math.hypot(x, y) > 40 or any(bev_overlap(b, o, 0.5) for o in fr["boxes"] + [EGO]) or not oracle.free(b):
                continue
            truth = map_road(map_root, fr, b)
            dist = next(f"{lo}-{hi}m" for lo, hi in BINS if math.hypot(x, y) < hi)
            gz = oracle.ground_z(x, y)
            for mode, g in tools.items():
                if truth is not None:
                    ok = g.on_road(b)
                    for key in (grp, dist, "all"):
                        road[mode, key, truth, ok] += 1
                if gz is not None:
                    zerr[mode].append((math.hypot(x, y), g.z(x, y) - gz))
    out = {"on_road": {}, "ground_z": {}}
    for mode in ("geom", "seg"):
        for key in ("all", "street", "parking", *(f"{lo}-{hi}m" for lo, hi in BINS)):
            c = lambda t, ok: road[mode, key, t, ok]
            out["on_road"][f"{mode} {key}"] = {"road_pass": pct(c(True, True), c(True, True) + c(True, False)),
                                               "offroad_block": pct(c(False, False), c(False, False) + c(False, True))}
        for lo, hi in BINS:
            e = np.array([d for r, d in zerr[mode] if lo <= r < hi])
            # vật đặt đúng mặt đất thật: khe = z_thật − z_tool = −e; E3_float khi > 0,45, E3_sink khi < −0,25
            out["ground_z"][f"{mode} {lo}-{hi}m"] = {
                "n": len(e), "median_abs_m": round(float(np.median(np.abs(e))), 3) if len(e) else None,
                "p95_abs_m": round(float(np.percentile(np.abs(e), 95)), 3) if len(e) else None,
                "false_E3": pct(int(((-e > validate.FLOAT_M) | (-e < -validate.SINK_M)).sum()), len(e))}
    return out


# ---------------------------------------------------------------- 3: B0 / P1 sinh không có bản đồ, chấm lại
def rescore(syn: dict, real: dict, map_root: str) -> dict:
    """Từng vật chèn: E2 theo bản đồ (phương tiện), E3 theo z của lidarseg. Scene hợp lệ = không vật nào bị đáp án bác."""
    obj, sc = Counter(), Counter()
    for fr in syn["frames"].values():
        ins = [b for b in fr["boxes"] if b.get("synthetic")]
        if not ins:
            continue
        p = real["frames"][fr["parent"]]
        oracle = Seg(read_pts(real, p), read_seg(real, p))
        bad = unsure = False
        for b in ins:
            t = map_road(map_root, fr, b) if b["label"] in VEHICLES else True  # người đi bộ được lên vỉa hè
            gz = oracle.ground_z(b["x"], b["y"], 1.5)
            gap = None if gz is None else b["z"] - b["height"] / 2 - gz
            e3 = gap is not None and not -validate.SINK_M <= gap <= validate.FLOAT_M
            obj["n"] += 1
            obj["off_road_map"] += t is False
            obj["edge_map"] += t is None
            obj["float_sink_seg"] += e3
            obj["no_ground_truth"] += gap is None
            bad |= t is False or e3
            unsure |= t is None or gap is None
        sc["n"] += 1
        sc["valid"] += not bad
        sc["sure"] += not unsure
    return {"valid_oracle": pct(sc["valid"], sc["n"]), "oracle_decided_all": pct(sc["sure"], sc["n"]), "objects": dict(obj)}


def flat_traps(syn: dict, real: dict, out: Path, seed: int, tries: int = 400) -> set:
    """Mỗi scene: dời một xe đã chèn sang chỗ lidarseg nói chắc là vỉa hè/bãi/cỏ, trống vật cản, đáy trên mặt đất thật."""
    rng = np.random.default_rng(seed)
    (out / "points").mkdir(parents=True, exist_ok=True)
    frames, answer = {}, set()
    for fid, fr in sorted(syn["frames"].items()):
        idx = [i for i, b in enumerate(fr["boxes"]) if b.get("synthetic") and b["label"] in VEHICLES]
        if not idx:
            continue
        p = real["frames"][fr["parent"]]
        oracle = Seg(read_pts(real, p), read_seg(real, p))
        i = int(rng.choice(idx))
        b = fr["boxes"][i]
        for _ in range(tries):
            c = dict(b, x=float(rng.uniform(-35, 35)), y=float(rng.uniform(-35, 35)))
            gz = oracle.ground_z(c["x"], c["y"], 1.5)
            if gz is None or not oracle.not_road(c) or not oracle.free(c):
                continue
            if any(bev_overlap(c, o, 0.3) for j, o in enumerate(fr["boxes"] + [EGO]) if j != i):
                continue
            dz = gz + b["height"] / 2 - b["z"]
            scene = read_pts(syn, fr)
            scene[in_box(scene, b), :3] += (c["x"] - b["x"], c["y"] - b["y"], dz)
            scene.astype(np.float32).tofile(out / "points" / f"{fid}.bin")
            boxes = [dict(o) for o in fr["boxes"]]
            boxes[i] = dict(c, z=b["z"] + dz)
            frames[fid] = dict(fr, bin=str((out / "points" / f"{fid}.bin").resolve()), boxes=boxes,
                               parent_bin=str(Path(syn["_root"], fr["parent_bin"]).resolve()))
            answer.add((fid, i))
            break
    save_ds({"name": "flat-traps", "frames": frames}, out / "dataset.json")
    return answer


def pipeline(real: dict, map_root: str, out: Path, k: int, seed: int) -> dict:
    res = {}
    for mode in ("geom", "seg"):
        ds = strip(real, mode)
        for arm in ("b0", "p1"):
            d = out / f"{mode}_{arm}"
            stats = insert.run(ds, d, arm, k, seed)
            syn = load_ds(d / "dataset.json")
            rows, scenes = validate.check(syn)
            s = validate.summarize(rows, scenes)
            res[f"{mode} {arm}"] = {"inserted": stats["inserted"],
                                    "valid_checker": pct(s["valid_official"], s["scenes"]),
                                    **rescore(syn, real, map_root)}
        ans = flat_traps(load_ds(out / f"{mode}_p1" / "dataset.json"), real, out / f"{mode}_flat_traps", seed)
        rows, _ = validate.check(load_ds(out / f"{mode}_flat_traps" / "dataset.json")) if ans else ([], {})
        hit = [set(r["codes"].split()) for r in rows if (r["scene"], r["idx"]) in ans]
        res[f"{mode} flat_traps"] = {"caught_E2_or_E4": pct(sum(bool(c & {"E2_off_road", "E4_occupied"}) for c in hit), len(hit)),
                                     "also_E3": pct(sum(bool(c & {"E3_float", "E3_sink"}) for c in hit), len(hit))}
    return res


# ---------------------------------------------------------------- báo cáo
def report(r: dict) -> str:
    m, pr, pl = r["meta"], r["probe"], r["pipeline"]
    L = [f"# Độ chính xác khi không có bản đồ — {m['frames']} frame nuScenes {m['version']}", "",
         f"`{m['cmd']}` · {m['seconds']} s · seed {m['seed']}", "",
         "**geom** = không bản đồ, không lidarseg (bản web, bộ VF). **seg** = không bản đồ, có lidarseg. "
         "Đáp án: bản đồ cho \"đúng đường\" (9 điểm đáy hộp, mép ±0,5 m bỏ qua), lidarseg cho độ cao mặt đất.", "",
         "## 1. on_road tại chỗ ngẫu nhiên trống vật cản (hộp cỡ ô tô, trong 40 m)", "",
         "| Chế độ | Nhóm | Đường thật được cho qua | Ngoài đường bị chặn |", "|---|---|---|---|"]
    L += [f"| {k.split()[0]} | {k.split()[1]} | {fmt(v['road_pass'])} | {fmt(v['offroad_block'])} |" for k, v in pr["on_road"].items()]
    L += ["", "## 2. Độ cao mặt đất: tool − trung vị z điểm lidarseg flat.* trong 0,75 m", "",
          "| Chế độ | Khoảng cách | Số chỗ | Trung vị \\|sai\\| | P95 \\|sai\\| | Vật đặt đúng mà bị E3 |", "|---|---|---|---|---|---|"]
    L += [f"| {k.split()[0]} | {k.split()[1]} | {v['n']} | {v['median_abs_m']} m | {v['p95_abs_m']} m | {fmt(v['false_E3'])} |"
          for k, v in pr["ground_z"].items()]
    L += ["", "## 3. Scene hợp lệ: checker của tool vs đáp án độc lập", "",
          "| Chế độ, nhánh | Vật chèn | Hợp lệ theo checker (E1–E3) | Hợp lệ theo đáp án | Đáp án kết luận được cả scene | Vật bị đáp án bác |",
          "|---|---|---|---|---|---|"]
    L.insert(-2, "\"Hợp lệ theo đáp án\" = không vật nào bị đáp án bác; vật chờm mép hoặc không có mặt đất thật được tính là qua, "
                 "nên đây là cận trên. Cột kế bên cho biết bao nhiêu scene đáp án kết luận được hết.")
    L.insert(-2, "")
    for key in ("geom b0", "geom p1", "seg b0", "seg p1"):
        v = pl[key]
        o = v["objects"]
        L.append(f"| {key} | {v['inserted']} | {fmt(v['valid_checker'])} | {fmt(v['valid_oracle'])} | {fmt(v['oracle_decided_all'])} "
                 f"| ngoài đường {o.get('off_road_map', 0)}, lơ lửng/chìm {o.get('float_sink_seg', 0)} "
                 f"(chờm mép {o.get('edge_map', 0)}, không có mặt đất thật {o.get('no_ground_truth', 0)}) |")
    L += ["", "Bẫy mới: dời một xe đã chèn của P1 lên chỗ lidarseg nói chắc là vỉa hè, bãi hoặc cỏ, giữ đáy trên mặt đất thật.", "",
          "| Chế độ | Checker bắt được (E2 hoặc E4) | Cũng bật E3 (mặt đất ước lượng không bám cỏ, vỉa hè cao) |", "|---|---|---|"]
    L += [f"| {mode} | {fmt(pl[f'{mode} flat_traps']['caught_E2_or_E4'])} | {fmt(pl[f'{mode} flat_traps']['also_E3'])} |"
          for mode in ("geom", "seg")]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", type=Path, required=True, help="thư mục nuScenes (v1.0-*/, samples/)")
    ap.add_argument("--seg-root", type=Path, help="thư mục giải nén nuScenes-lidarseg nếu khác --root")
    ap.add_argument("--map-root", type=Path, required=True, help="thư mục có expansion/*.json của map expansion")
    ap.add_argument("--version", default="v1.0-mini")
    ap.add_argument("--out", type=Path, default=Path("out_verify"))
    ap.add_argument("--every", type=int, default=4, help="lấy 1 frame mỗi N frame (1 = tất cả)")
    ap.add_argument("--probes", type=int, default=80, help="số chỗ thử ngẫu nhiên mỗi frame")
    ap.add_argument("--k", type=int, default=3)
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")  # console Windows mặc định cp1252 không in được tiếng Việt
    t0 = time.perf_counter()
    ds = adapters.nusc(a.root, a.version, a.seg_root)
    if not all(fr.get("seg") for fr in ds["frames"].values()):
        sys.exit("Thiếu lidarseg: giải nén nuScenes-lidarseg vào --root hoặc chỉ bằng --seg-root.")
    if not (a.map_root / "expansion").is_dir():
        sys.exit(f"Không thấy {a.map_root / 'expansion'}: --map-root phải là thư mục chứa expansion/.")
    order = sorted(ds["frames"].items(), key=lambda kv: (kv[1]["group"], kv[1]["ts"]))
    ds["frames"], ds["_root"] = dict(order[::a.every]), a.out.resolve()
    a.out.mkdir(parents=True, exist_ok=True)
    mr = str(a.map_root.resolve())
    r = {"meta": {"version": a.version, "frames": len(ds["frames"]), "seed": a.seed, "cmd": "python3 -I " + " ".join(sys.argv)}}
    for name, fn in (("probe", lambda: probe(ds, mr, a.probes, a.seed)), ("pipeline", lambda: pipeline(ds, mr, a.out, a.k, a.seed))):
        t = time.perf_counter()
        r[name] = fn()
        print(f"[{name}] {time.perf_counter() - t:.0f} s", flush=True)
    r["meta"]["seconds"] = round(time.perf_counter() - t0)
    (a.out / "summary.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    (a.out / "report.md").write_text(report(r), encoding="utf-8")
    print(report(r))
