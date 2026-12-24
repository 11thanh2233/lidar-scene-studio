"""Tự kiểm trên dữ liệu dựng sẵn, không cần dataset: python test_selfcheck.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # để chạy được với python3 -I
import io
import math

import numpy as np

from adapters import quat_R
from core import Ground, bev_overlap, in_box, occlude, recount, wilson
from insert import bank_frames, obstacles, place_at, rotate, tip, trajectory
from weather import SPRAY_LEN, attenuate, simulate, spray_points

rng = np.random.default_rng(0)
box = dict(x=10.0, y=0.0, z=-1.0, length=4.0, width=2.0, height=1.6, yaw=0.0, label="Car")


def flat_scene(n=40000):
    """Mặt đường phẳng z = -1,8 trong bán kính 50 m, intensity ngẫu nhiên."""
    xy = rng.uniform(-50, 50, (n, 2))
    return np.column_stack([xy, np.full(n, -1.8), rng.uniform(0, 1, n)]).astype(np.float32)


def scan(boxes, seed=0):
    """Máy quét giả 32 tia ở gốc toạ độ: mặt đường phẳng z = -1,8 và các hộp đặc. Trả (x, y, z, intensity, ring)."""
    r = np.random.default_rng(seed)
    el, az = np.radians(np.linspace(-30, 10, 32)), np.radians(np.arange(0, 360, 0.33))
    E, A = np.meshgrid(el, az, indexing="ij")
    d = np.stack([np.cos(E) * np.cos(A), np.cos(E) * np.sin(A), np.sin(E)], -1).reshape(-1, 3)
    t = np.where(d[:, 2] < 0, -1.8 / np.minimum(d[:, 2], -1e-9), np.inf)
    for b in boxes:
        c, s = math.cos(b["yaw"]), math.sin(b["yaw"])
        R = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
        o, v = -np.array([b["x"], b["y"], b["z"]]) @ R, d @ R
        half = np.array([b["length"], b["width"], b["height"]]) / 2 - 0.02
        with np.errstate(divide="ignore", invalid="ignore"):
            t1, t2 = (-half - o) / v, (half - o) / v
        lo, hi = np.minimum(t1, t2).max(1), np.maximum(t1, t2).min(1)
        t = np.where((lo > 0) & (lo <= hi), np.minimum(t, lo), t)
    ok = t < 80
    return np.column_stack([d[ok] * t[ok, None], r.uniform(5, 30, ok.sum()), np.repeat(np.arange(32), len(az))[ok]]).astype(np.float32)


def check_expand():
    """Rải khoảng cách, hướng tiến của xe, kiểm nhãn (qc.py), AUC (realism.py), tuyết, Argoverse 2: trên máy quét giả."""
    import tempfile

    import insert
    import qc
    import realism
    import validate
    from core import GROUND_READERS, READERS, Ground, ground, rng_m, vis_level
    from weather import SNOW_RMAX

    r = np.random.default_rng(7)
    car = lambda x, y, yaw=0.0, **k: dict(dict(x=x, y=y, z=-1.0, length=4.4, width=1.8, height=1.6, yaw=yaw, label="car", vis=4), **k)
    clouds, frames = {}, {}
    for s in range(8):   # 8 cảnh, mỗi cảnh 2 frame; xe dồn về gần như dữ liệu thật
        cars = [car(d * math.cos(a), d * math.sin(a), r.uniform(0, 6.28), inst=f"s{s}c{i}")
                for i, (d, a) in enumerate(zip((8, 10, 12, 14, 17, 27, 38), r.permutation(7) * 0.9 + r.uniform(0, 0.3)))]
        for f in range(2):
            fid = f"s{s}f{f}"
            clouds[fid] = scan(cars, s)
            frames[fid] = {"bin": f"selfcheck:{fid}", "dim": 5, "group": f"s{s}", "source": "real", "ts": float(f), "boxes": [dict(b) for b in cars]}
    READERS["selfcheck"] = lambda key, fr: clouds[key]
    ds = {"name": "selfcheck", "_root": Path("."), "frames": frames}

    # --spread: vật chèn ra xa hơn, scene vẫn hợp lệ. Bản đồ giả coi mọi chỗ là đường: không bản đồ thì ngoài ~30 m hai vòng quét
    # cách nhau quá xa để biết đâu là mặt đường, vật nào cũng bị loại off_road. Vật gần chèn sau có thể che kín vật xa chèn trước (mất nhãn)
    GROUND_READERS["selfcheck"] = lambda fr, pts, boxes, parent=False, **kw: Ground(pts, boxes, masks=(np.ones((120, 120), bool),) * 2, **kw)
    mapped = dict(ds, adapter="selfcheck")
    bank = insert.build_bank(ds)
    freq = {"car": len(bank)}
    dist, clean = {}, True
    for spread in (False, True):
        dist[spread] = []
        for fid in list(frames)[::2]:
            pts, boxes, _ = insert.insert_one(mapped, fid, bank, freq, "p1", 3, 1, spread=spread)
            g = ground(mapped, frames[fid], clouds[fid], frames[fid]["boxes"])
            for i, b in enumerate(boxes):
                if b.get("synthetic"):
                    dist[spread].append(rng_m(b))
                    codes, _ = validate.check_box(b, boxes[:i] + boxes[i + 1:], g, None, pts, {})
                    clean &= not any(c.startswith("E") for c in codes)
    far = {k: np.mean(np.array(v) > 20) for k, v in dist.items()}
    assert clean and len(dist[True]) >= 22 and far[True] > far[False] + 0.2, (clean, {k: len(v) for k, v in dist.items()}, far)

    # mức lộ khi nhãn không có "vis": so với đáp án = số tia trúng xe khi có vật che / khi không có. Vật che rộng dần từ 0 tới kín
    target, blk = {k: v for k, v in car(20, 0, 0.4).items() if k != "vis"}, dict(car(8, 0), length=0.5, height=1.7)
    inside = lambda *bs: int(in_box(scan([target, *bs]), target, 0.05).sum())
    alone, levels = inside(), []
    for w, y in ((0.0, 0.0), (0.4, 0.7), (0.4, 0.0), (0.8, 0.0), (1.2, 0.3), (3.0, 0.0)):
        bs = [dict(blk, width=w, y=y)] if w else []
        truth = inside(*bs) / alone
        levels.append((vis_level(scan([target, *bs]), target), 1 + (truth >= 0.4) + (truth >= 0.6) + (truth >= 0.8), round(truth, 2)))
    assert all(abs(a - b) <= 1 for a, b, _ in levels) and levels[0][0] == 4 and levels[-1][0] == 1, levels
    assert vis_level(clouds["s0f0"], car(10, 0, vis=2)) == 2   # có sẵn thì dùng nguyên
    hid = {"name": "x", "_root": Path("."), "frames": {"h": {"bin": "selfcheck:h", "dim": 5, "group": "h", "boxes": [target, {k: v for k, v in blk.items() if k != "vis"}]}}}
    clouds["h"] = scan([target, dict(blk, width=1.0)])
    hid["frames"]["h"]["boxes"][1]["width"] = 1.0
    assert "h#0" not in [q["id"] for q in insert.build_bank(hid)] and "h#0" in [q["id"] for q in insert.build_bank(hid, min_vis=1)]

    # hướng tiến: bộ ghi forward = "x" thì hộp xe mang cảm biến dài theo x, nên xe cách 2,5 m bên hông không bị coi là đè lên nó
    side = car(0.0, 2.5)
    hit = lambda ds: "E1_overlap" in validate.check_box(side, [], ground(ds, frames["s0f0"], clouds["s0f0"], []), None, clouds["s0f0"], {})[0]
    assert hit(ds) and not hit(dict(ds, forward="x"))

    # qc.py: cài 7 lỗi mỗi loại vào frame sau của từng cảnh (nhãn sai, điểm giữ nguyên) thì bắt đủ; nhãn sạch không bị cờ nào
    assert not [q for q in qc.run(ds) if q["codes"]]
    broken = {"Q1_size": lambda b: b.update(length=b["length"] * 3), "Q3_flip": lambda b: b.update(yaw=b["yaw"] + math.pi),
              "E3_float": lambda b: b.update(z=b["z"] + 1.0), "E3_sink": lambda b: b.update(z=b["z"] - 0.6), "Q4_resize": lambda b: b.update(width=b["width"] * 1.3)}
    for code, spoil in broken.items():
        bad = dict(ds, frames={k: dict(f, boxes=[dict(b) for b in f["boxes"]]) for k, f in frames.items()})
        for s in range(7):
            spoil(bad["frames"][f"s{s}f1"]["boxes"][0])   # xe gần nhất, 8 m
        got = {q["scene"] for q in qc.run(bad) if code in q["codes"].split() and q["idx"] == 0}
        assert got == {f"s{s}f1" for s in range(7)}, (code, got)
    dup = dict(ds, frames={"a": dict(frames["s0f0"], boxes=[car(10, 0), car(10.2, 0)])})
    assert dict(qc.dup_flags(dup)) == {("a", 1): ["Q2_dup"]}
    # vật vắng một frame rồi hiện lại: không phải hai frame liền nhau nên không so hướng
    seq = lambda *bs: {"frames": {f"f{i}": {"group": "g", "ts": i, "boxes": b} for i, b in enumerate(bs)}}
    a, b = car(9, 0, inst="t"), car(9, 0, math.pi, inst="t")
    assert dict(qc.track_flags(seq([a], [b]))) == {("f1", 0): ["Q3_flip"]} and not qc.track_flags(seq([a], [], [b]))

    # AUC: tách hẳn = 1, đảo dấu = 0, điểm số bằng nhau hết = 0,5
    y = np.array([0, 0, 1, 1.0])
    assert realism.auc(np.arange(4.0), y) == 1 and realism.auc(-np.arange(4.0), y) == 0 and realism.auc(np.zeros(4), y) == 0.5

    # tuyết: mặt đường sáng lên, bông tuyết chỉ ở gần, tuyết to mất nhiều điểm xa hơn; tham số ghi rõ là chưa hiệu chỉnh
    pts = clouds["s0f0"]
    rr = lambda a: np.linalg.norm(a[:, :3], axis=1)
    out, prm = simulate(pts, frames["s0f0"]["boxes"], "snow", np.random.default_rng(1), snow=5.0)
    heavy, _ = simulate(pts, frames["s0f0"]["boxes"], "snow", np.random.default_rng(1), snow=20.0)
    assert prm["calibrated"] is False and out.shape[1] == pts.shape[1]
    assert (rr(heavy) > 30).sum() < (rr(out) > 30).sum() <= (rr(pts) > 30).sum()
    assert (rr(out) < 3.5).sum() > 30 and (rr(pts) < 3.5).sum() == 0 and SNOW_RMAX == 10   # mặt đường gần nhất cách 3,6 m

    # Argoverse 2: gốc toạ độ của log là mặt đất dưới cầu sau; đọc xong phải về cảm biến, mặt đường ở -1,8 m, điểm vẫn nằm trong hộp
    try:
        import pyarrow as pa
        import pyarrow.feather as feather
    except ImportError:
        return   # pyarrow chỉ cần cho bộ này
    from adapters import av2
    org, box0 = np.array([1.3, 0.0, 1.8]), frames["s0f0"]["boxes"][0]
    with tempfile.TemporaryDirectory() as d:
        log = Path(d) / "split" / "log0"
        save = lambda rel, **cols: ((log / rel).parent.mkdir(parents=True, exist_ok=True), feather.write_feather(pa.table(cols), log / rel))
        q = dict(qw=[1.0], qx=[0.0], qy=[0.0], qz=[0.0])
        save("calibration/egovehicle_SE3_sensor.feather", sensor_name=["ring_front_center", "up_lidar"], **{k: v * 2 for k, v in q.items()},
             tx_m=[9.0, org[0]], ty_m=[9.0, org[1]], tz_m=[9.0, org[2]])
        save("city_SE3_egovehicle.feather", timestamp_ns=[5], **q, tx_m=[100.0], ty_m=[0.0], tz_m=[0.0])
        save("sensors/lidar/5.feather", **{k: (pts[:, i] + (org[i] if i < 3 else 0)).astype(np.float64) for i, k in enumerate(("x", "y", "z", "intensity"))},
             laser_number=pts[:, 4].astype(np.int64))
        save("annotations.feather", timestamp_ns=[5], track_uuid=["u"], category=["REGULAR_VEHICLE"], length_m=[4.4], width_m=[1.8], height_m=[1.6],
             qw=[math.cos(box0["yaw"] / 2)], qx=[0.0], qy=[0.0], qz=[math.sin(box0["yaw"] / 2)],
             tx_m=[box0["x"] + org[0]], ty_m=[box0["y"] + org[1]], tz_m=[box0["z"] + org[2]])
        got = av2(Path(d) / "split", Path(d) / "bins")
        fr = got["frames"]["log0_5"]
        back = np.fromfile(fr["bin"], np.float32).reshape(-1, 5)
        g = ground(got, fr, back, fr["boxes"])
    assert np.allclose(back, pts, atol=1e-4) and abs(g.z(12.0, 3.0) + 1.8) < 0.05 and fr["pose"]["t"] == [101.3, 0.0, 1.8]
    assert fr["boxes"][0]["label"] == "car" and in_box(back, fr["boxes"][0]).sum() == in_box(pts, box0).sum() > 50


def demo():
    # hình học hộp
    assert bev_overlap(box, dict(box, x=13.0)) and not bev_overlap(box, dict(box, x=14.1))
    assert bev_overlap(box, dict(box, x=14.1), margin=0.3)  # khe hở 0,1 m < 0,3 m
    assert not bev_overlap(box, dict(box, y=2.5, yaw=math.pi / 2, x=15.5))
    pts = np.array([[11.9, 0.9, -1.0, 0], [12.1, 0, -1.0, 0], [10, 0, 0.0, 0]], np.float32)
    assert in_box(pts, box).tolist() == [True, False, False]

    # xoay quanh cảm biến giữ nguyên khoảng cách và số điểm trong hộp
    obj = np.column_stack([rng.uniform(8, 12, 200), rng.uniform(-1, 1, 200), rng.uniform(-1.8, -0.2, 200), np.ones(200)])
    p, b = rotate(obj, box, 1.234)
    assert np.allclose(np.hypot(p[:, 0], p[:, 1]), np.hypot(obj[:, 0], obj[:, 1]))
    assert in_box(p, b).sum() == in_box(obj, box).sum() == 200

    # z-buffer hai chiều: tường trước che vật, vật đổ bóng lên tường sau
    yz = np.stack(np.meshgrid(np.linspace(-8, 8, 1600), np.linspace(-1.8, 1, 300)), -1).reshape(-1, 2)  # đủ dày: mọi pixel có tia
    wall = lambda x: np.column_stack([np.full(len(yz), x), yz, np.ones(len(yz))])
    keep_s, keep_o = occlude(wall(5.0), obj)
    assert keep_o.mean() < 0.1 and keep_s.all()
    keep_s, keep_o = occlude(wall(20.0), obj)
    assert keep_o.all() and 0.05 < (~keep_s).mean() < 0.6

    # mặt đất + vùng lái được trên mặt phẳng
    scene = flat_scene()
    g = Ground(scene)
    assert abs(g.z(10.0, 5.0) + 1.8) < 0.05
    assert g.on_road(dict(box, z=-1.0)) and not g.on_road(dict(box, x=80.0))
    scene_wall = np.vstack([scene, np.column_stack([rng.uniform(19, 23, 500), rng.uniform(-1, 1, 500), rng.uniform(-1.2, 0, 500), np.ones(500)])]).astype(np.float32)
    assert not Ground(scene_wall).on_road(dict(box, x=21.0))

    # đặt tay: vật nguồn ở (10; 0) đặt tại (0; 10,5) thì tâm hộp trùng điểm chọn, hộp vẫn ôm đủ điểm;
    # điểm chọn chồng lên hộp có sẵn thì bị loại, lý do ghi là overlap
    donor = {"box": box, "pts": obj.astype(np.float32), "gz": -1.8}
    why = {"overlap": 0}
    _, o, b, info = place_at(donor, scene, [], g, obstacles(scene, g), 0.0, 10.5, why)
    assert (b["x"], b["y"]) == (0.0, 10.5) and abs(b["yaw"] - math.pi / 2) < 1e-6 and info["dr"] == 0.5
    assert len(o) > 150 and in_box(o, b).all()
    assert place_at(donor, scene, [b], g, obstacles(scene, g), 0.0, 11.0, why) is None and why["overlap"] == 1
    # chọn hướng: hộp quay đúng hướng yêu cầu, điểm quay theo nên vẫn nằm trọn trong hộp
    _, o, b, info = place_at(donor, scene, [], g, obstacles(scene, g), 0.0, 10.5, why, yaw=math.pi / 2 + 0.2)
    assert abs(b["yaw"] - math.pi / 2 - 0.2) < 1e-6 and abs(info["spin"] - 0.2) < 1e-3 and in_box(o, b).all() and len(o) > 150
    _, o, b, info = place_at(donor, scene, [], g, obstacles(scene, g), 0.0, 10.5, why, yaw=math.pi / 2 - 0.2)
    assert abs(info["spin"] + 0.2) < 1e-3 and in_box(o, b).all()  # lệch âm: xoay ngược lại, không phải gần đủ một vòng

    # cảnh tai nạn: free cho phép chồng lên hộp có sẵn; xe lật nghiêng đổi chỗ rộng ↔ cao, đáy hộp giữ nguyên, điểm vẫn trong hộp
    assert place_at(donor, scene, [b], g, obstacles(scene, g), 0.0, 11.0, why, free=True) is not None
    p2, b2 = obj.astype(np.float32).copy(), dict(box)
    tip(p2, b2, "side")
    assert (b2["width"], b2["height"]) == (1.6, 2.0) and abs(b2["z"] - 1.0 + 1.8) < 1e-6 and in_box(p2, b2).all()
    # quỹ đạo: xe mang cảm biến tiến 5 m theo +y giữa hai frame. Vật đứng yên thì lùi 5 m trong frame sau;
    # vật đi ngang 4 m thì frame sau ở đúng điểm cuối, hướng 0 rad
    pose = lambda t: {"R": np.eye(3).tolist(), "t": t}
    seq = {"frames": {"f0": {"bin": "0", "group": "s", "ts": 0.0, "pose": pose([0, 0, 0])},
                      "f1": {"bin": "1", "group": "s", "ts": 0.5, "pose": pose([0, 5, 0])}}}
    assert trajectory(seq, "f0", (2, 10), (2, 10), 2)["f1"] == {"x": 2.0, "y": 5.0, "yaw": 0.0}
    assert trajectory(seq, "f0", (2, 10), (6, 10), 2) == {"f0": {"x": 2.0, "y": 10.0, "yaw": 0.0}, "f1": {"x": 6.0, "y": 5.0, "yaw": 0.0}}
    # theo vận tốc: 2 m/s hướng +x, sau 0,5 giây đi được 1 m; điểm thứ hai chỉ cho hướng, xa bao nhiêu cũng vậy
    assert trajectory(seq, "f0", (2, 10), (6, 10), 2, speed=2.0)["f1"] == trajectory(seq, "f0", (2, 10), (99, 10), 2, speed=2.0)["f1"] == {"x": 3.0, "y": 5.0, "yaw": 0.0}
    # cả scene, đứng ở frame sau: điểm đầu/cuối rơi vào frame đầu/cuối của scene; theo vận tốc thì frame trước được tính lùi lại
    assert trajectory(seq, "f1", (2, 5), (6, 5), 2, whole=True) == {"f0": {"x": 2.0, "y": 10.0, "yaw": 0.0}, "f1": {"x": 6.0, "y": 5.0, "yaw": 0.0}}
    assert trajectory(seq, "f1", (3, 5), (6, 5), 2, speed=2.0, whole=True) == {"f0": {"x": 2.0, "y": 10.0, "yaw": 0.0}, "f1": {"x": 3.0, "y": 5.0, "yaw": 0.0}}
    assert list(trajectory(seq, "f1", (3, 5), (6, 5), 2)) == ["f1"]   # không chọn cả scene: chỉ từ frame đang mở
    try:
        trajectory(seq, "f1", (3, 5), (3, 5), 2, speed=2.0)   # hai điểm trùng nhau: không có hướng
        raise SystemExit("phải báo thiếu hướng")
    except ValueError:
        pass

    # nhãn 0 điểm bị bỏ
    keep, dropped = recount(scene, [box, dict(box, z=0.5, height=0.3)])  # hộp thứ hai lơ lửng trên không: 0 điểm
    assert len(dropped) == 1 and len(keep) == 1 and keep[0]["n_pts"] > 0

    # thời tiết: sương xoá điểm xa nhiều hơn điểm gần; naive xoá đều
    far = lambda a: (np.hypot(a[:, 0], a[:, 1]) > 30).mean()
    fog, _ = simulate(scene, [], "fog", np.random.default_rng(1), v=40)
    naive, _ = simulate(scene, [], "naive", np.random.default_rng(1), p=0.3)
    assert len(fog) < len(scene) and far(fog) < 0.5 * far(scene)

    # điểm sương (soft target như LiDAR_fog_sim): dồn về đỉnh tiếng vọng sương ~4–5 m ở mọi tầm nhìn, sương càng loãng
    # càng ít, không trôi ra xa theo V. Tia gốc đều ở 8–80 m nên điểm nào dưới 7 m là điểm sương
    n_ray = 20000
    g = np.random.default_rng(3)
    R_ray, az_ray = g.uniform(8, 80, n_ray), g.uniform(0, 2 * np.pi, n_ray)
    rays = np.column_stack([R_ray * np.cos(az_ray), R_ray * np.sin(az_ray), np.zeros(n_ray), g.random(n_ray)])
    near_r = {}
    for v in (20, 50, 300):
        out = attenuate(rays, 3 / v, np.random.default_rng(4), beta=0.046 / v)
        r = np.linalg.norm(out[:, :3], axis=1)
        near_r[v] = r[r < 7]
    assert len(near_r[20]) > len(near_r[50]) > 0 and len(near_r[300]) == 0
    assert 3 < np.median(near_r[20]) < 6 and 3 < np.median(near_r[50]) < 6
    assert abs(len(naive) / len(scene) - 0.7) < 0.02 and abs(far(naive) - far(scene)) < 0.02

    # bụi nước: xe ở x = 15 chạy ra xa, tường ở x = 30. Tia tới tường xuyên qua khối bụi sau đuôi xe (x từ 6 tới 13):
    # một phần điểm tường trượt về trong khối đó, đúng trên tia cũ; xe đỗ thì không có bụi
    wall = np.column_stack([np.full(4000, 30.0), rng.uniform(-1.2, 1.2, 4000), rng.uniform(-1.7, -0.9, 4000), np.ones(4000)])
    car = dict(box, x=15.0)
    wet, n_spray = spray_points(wall, [car], np.random.default_rng(2), 1.0)
    moved = wet[:, 0] < 29
    assert n_spray == moved.sum() > 100 and wet[moved, 3].max() <= wall[:, 3].min()
    assert wet[moved, 0].min() >= 13 - SPRAY_LEN - 1e-6 and wet[moved, 0].max() <= 13 + 1e-6
    assert np.allclose(wet[moved, 1] / wet[moved, 0], wall[moved, 1] / wall[moved, 0])  # vẫn nằm trên tia cũ
    assert spray_points(wall, [dict(car, moving=False)], np.random.default_rng(2), 1.0)[1] == 0

    # lỗi cảm biến: vòng chết mất sạch điểm, góc bị che không còn điểm nào, điểm ma nằm trên tia cũ và gần hơn bề mặt thật
    ringed = np.column_stack([flat_scene(20000), rng.integers(0, 32, 20000)]).astype(np.float32)
    out, prm = simulate(ringed, [], "sensor", np.random.default_rng(3), rings=4, sector=60, ghosts=500)
    real, ghost = out[:-500], out[-500:]
    assert len(prm["dead_rings"]) == 4 and not np.isin(real[:, 4], prm["dead_rings"]).any()
    az = np.degrees(np.arctan2(real[:, 1], real[:, 0]))
    assert np.abs((az - prm["sector_at_deg"] + 180) % 360 - 180).min() > 30
    assert (np.linalg.norm(ghost[:, :3], axis=1) >= 1.5 - 1e-4).all() and (ghost[:, 3] == real[:, 3].min()).all()
    assert simulate(ringed, [], "sensor", rng)[0].shape == ringed.shape   # tham số 0: không đổi gì

    # quaternion nuScenes (w, x, y, z): xoay 90° quanh z đưa trục x thành trục y
    R = quat_R([math.cos(math.pi / 4), 0, 0, math.sin(math.pi / 4)])
    assert np.allclose(R @ [1, 0, 0], [0, 1, 0]) and np.allclose(R @ R.T, np.eye(3))

    # chiếu cuboid lên ảnh: camera nhìn theo +x của LiDAR; hộp phía trước vẽ quanh tâm ảnh, hộp phía sau không vẽ gì
    from PIL import Image
    from tools import project_boxes
    blank = io.BytesIO()
    Image.new("RGB", (200, 100)).save(blank, "JPEG")
    cam = {"K": [[100, 0, 100], [0, 100, 50], [0, 0, 1]], "R": [[0, -1, 0], [0, 0, -1], [1, 0, 0]], "t": [0, 0, 0]}
    shot = lambda b: np.asarray(Image.open(io.BytesIO(project_boxes(io.BytesIO(blank.getvalue()), cam, [b])))).max(2)
    ahead = shot(dict(box, z=0.0))
    assert ahead[35:65, 80:120].max() > 120 and ahead[:, :60].max() < 60 and ahead[:, 140:].max() < 60
    assert shot(dict(box, x=-10.0, z=0.0)).max() < 60
    assert shot(dict(box, x=1.5, z=0.0)).max() > 120  # hộp cắt qua camera: cạnh bị cắt ở mặt phẳng gần, không lỗi

    # nd.py (bản numpy cho trình duyệt) phải cho cùng kết quả với scipy.ndimage ở đúng các cách gọi của core.py
    import nd
    from scipy import ndimage
    a, m = rng.normal(size=(40, 50)), rng.random((40, 50)) < 0.45
    d = np.where(rng.random((40, 50)) < 0.3, np.inf, rng.uniform(1, 50, (40, 50)))
    assert np.allclose(nd.uniform_filter(a, 3, mode="nearest"), ndimage.uniform_filter(a, 3, mode="nearest"))
    assert np.array_equal(nd.minimum_filter(d, size=5), ndimage.minimum_filter(d, size=5))
    assert np.array_equal(nd.binary_closing(m, np.ones((5, 5), bool)), ndimage.binary_closing(m, np.ones((5, 5), bool)))
    la, na = nd.label(m)
    lb, nb = ndimage.label(m)
    assert na == nb and len(set(zip(la[m].tolist(), lb[m].tolist()))) == na  # cùng cách chia vùng, chỉ khác số nhãn
    q = rng.uniform(-3, 45, (2, 500))
    assert np.allclose(nd.map_coordinates(a, q, order=1, mode="nearest"), ndimage.map_coordinates(a, q, order=1, mode="nearest"))

    check_expand()

    lo, hi = wilson(0, 30)
    assert lo == 0 and 0.10 < hi < 0.12  # 0 lỗi trên 30 mẫu: tỉ lệ thật vẫn có thể tới ~11%

    # detcheck: ghép detection với hộp. Điểm cao chọn trước, đúng lớp, trong khoảng cách, mỗi hộp một detection
    from detcheck import diff_ci, match
    gt = [dict(x=10.0, y=0.0, label="car"), dict(x=11.5, y=0.0, label="car"), dict(x=30.0, y=0.0, label="pedestrian")]
    dt = [[10.6, 0, 0, 4, 2, 1.6, 0, 0.9, "car"], [10.1, 0, 0, 4, 2, 1.6, 0, 0.5, "car"],  # 0,9 lấy hộp 0; 0,5 chỉ còn hộp 1, cách 1,4 m
          [30.2, 0, 0, 1, 1, 1.8, 0, 0.8, "car"], [30.0, 0.3, 0, 1, 1, 1.8, 0, 0.2, "pedestrian"]]
    got, fp = match(gt, dt, 0.3, 1.0)
    assert got[0][7] == 0.9 and got[1] is None and got[2] is None and fp == 2  # sai lớp và dưới ngưỡng đều không tính
    got, fp = match(gt, dt, 0.1, 2.0)
    assert [g and g[7] for g in got] == [0.9, 0.5, 0.2] and fp == 1
    same = [dict(donor=str(i % 7), ins=1 if i % 3 else None, don=1 if i % 3 else None) for i in range(60)]
    assert diff_ci(same) == (0.0, 0.0, 0.0)  # vật chèn và vật nguồn giống hệt nhau: hiệu đúng bằng 0

    # một nhân, hai bản: web/py/ phải là bản chép nguyên của các module ở gốc, không được sửa riêng
    # kho thưa: lớp hiếm (3 frame trong 1000) không được rơi mất khi lấy một trong mỗi 8 frame
    fake = {"frames": {f"f{i}": {"boxes": [{"label": "car"}] + ([{"label": "child"}] if i in (5, 13, 21) else [])}
                       for i in range(1000)}}
    kept = bank_frames(fake, 8, per_label=50)
    assert {"f5", "f13", "f21"} <= set(kept) and len(kept) == 125 + 3, len(kept)
    web = Path(__file__).resolve().parent / "web" / "py"
    stale = sorted(f.name for f in web.glob("*.py") if f.read_bytes() != (web.parent.parent / f.name).read_bytes())
    assert not stale, f"web/py lệch với nhân: {stale}. Chạy: sh web/sync.sh"

    # nhật ký MCP: dòng ghi dở bị bỏ qua, thống kê theo tool và phiên, mới nhất trước
    import json, tempfile
    from app import mcp_log
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "mcp_calls.jsonl"
        rec = lambda **k: json.dumps({"session": "s1", "client": "cc 1", "ts": "t", **k})
        f.write_text("\n".join([rec(method="initialize", ok=True, ms=0), rec(method="tools/call", tool="a", ok=True, ms=10),
                                rec(method="tools/call", tool="a", ok=False, ms=30), rec(method="tools/call", tool="b", ok=True, ms=5), '{"cut']))
        log = mcp_log(500, f)
        assert [e["method"] for e in log["entries"]] == ["tools/call"] * 3 + ["initialize"]
        assert log["tools"][0] == {"tool": "a", "calls": 2, "errors": 1, "max_ms": 30, "last": "t", "avg_ms": 20}, log["tools"]
        assert log["sessions"][0]["calls"] == 3 and log["sessions"][0]["errors"] == 1
        assert len(mcp_log(2, f)["entries"]) == 1   # 2 dòng cuối, một dòng hỏng
    print("OK")


if __name__ == "__main__":
    demo()
