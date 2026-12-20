"""weather.py — mô phỏng mưa / sương trên point cloud thật hoặc đã chèn vật, rồi đếm lại điểm cho mọi nhãn.

Ba mô hình, cùng giao diện, để so baseline -> pilot:
  naive  đúng câu chữ của đề: bỏ ngẫu nhiên ĐỀU p% số điểm + nhiễu Gauss (baseline; thực chất là lỗi mật độ cảm biến)
  sensor lỗi cảm biến, không phải thời tiết: vòng quét chết, góc bị che kín, điểm ma do nhiễu chéo (sensor_fault)
  fog    suy giảm hai chiều exp(-2αR), α = 3/V (Koschmieder, V = tầm nhìn m) + tán xạ ngược của màn sương theo
         từng tia (soft target, như LiDAR_fog_sim): tia nào có tiếng vọng sương mạnh hơn vật thì điểm dời về ~4–5 m
  rain   cùng cơ chế với α theo cường độ mưa (mm/h) + mặt đường ướt (khớp với mưa thật nuScenes) + điểm giọt mưa gần
  snow   cùng cơ chế, α theo tầm nhìn trong tuyết + bông tuyết gần cảm biến + mặt đất phủ tuyết sáng hơn. CHƯA HIỆU CHỈNH:
         nuScenes không có tuyết, mọi hằng số SNOW_* là ước đoán (nguồn để khớp: CADC, Canadian Adverse Driving Conditions)

Cơ chế chung (phụ thuộc KHOẢNG CÁCH và ĐỘ PHẢN XẠ, không bỏ đều):
  công suất nhận P ∝ ρ·exp(-2αR)/R². Một điểm đã có trong trời quang nghĩa là P ≥ P_min. Giả định vật phản xạ
  kém nhất (ρ_min) ở tầm xa nhất (R_max) vừa đủ ngưỡng, suy ra biên độ dư m = (ρ/ρ_min)·(R_max/R)².
  Trong thời tiết xấu điểm còn lại khi m·exp(-2αR) ≥ 1.

  python weather.py apply  --ds out/p1/dataset.json --out out/p1_fog50 --model fog --v 50
  python weather.py apply  --ds out/p1/dataset.json --out out/p1_rain25 --model rain --rate 25
  python weather.py stress --ds data/vf.json --out out/stress      # đường cong "nhãn sống sót" theo mức thời tiết
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # để chạy được với python3 -I

import argparse
import csv
import json
import math
from collections import defaultdict
from pathlib import Path

import numpy as np

from core import META_KEYS, MIN_PTS, VEHICLES, VERSION, Ground, in_box, load_ds, read_pts, recount, rng_m, save_ds

RHO_MIN = 0.05  # ponytail: độ phản xạ nhỏ nhất còn thấy ở R_max. Núm hiệu chỉnh: khớp với mưa thật nuScenes rồi sửa.


def rain_alpha(rate: float, model: str = "lisa") -> float:
    """Hệ số tắt dần (1/m) theo cường độ mưa (mm/h).

    Hai nguồn lệch nhau ~25 lần, nên KHÔNG chọn bằng mắt:
      lisa   ~1,5e-3 ở 10 mm/h (lý thuyết Mie trên phân bố Marshall–Palmer) -> 3,8e-4·R^0,6
      goodin 0,01·R^0,6 (Goodin 2019: exp(-0,02·R^0,6·z) là suy giảm hai chiều)
    Mặc định lisa vì đo đạc buồng mưa cho thấy mưa 905 nm ảnh hưởng nhẹ. Hiệu chỉnh bằng --alpha-scale.
    """
    return (3.8e-4 if model == "lisa" else 0.01) * rate ** 0.6


# Mặt đường ướt, khớp với 56 scene mưa so với 29 scene khô của nuScenes trainval06 (Boston, 18/09/2018; calib_rain.py):
# mặt đất mất 6% số điểm ở 5–10 m, 39% ở 10–15 m, 55% ở 15–20 m, 63–68% ở 20–30 m; intensity trung vị còn 13%.
WET_LMAX, WET_R0, WET_S = 0.60, 6.0, 8.0  # tỉ lệ mất tối đa, khoảng cách bắt đầu mất (m), độ dài đặc trưng (m)
WET_DIM = 0.87                             # mức giảm intensity của mặt đường còn lại

# Độ ướt theo cường độ mưa (khi không truyền wet): màng nước phủ kín độ nhám mặt đường rất nhanh (Gallaway 1979: độ dày
# màng nước ∝ I^0,59, vượt độ nhám ~1 mm ngay ở mưa vừa), nên từ khoảng 10 mm/h đường đã ướt hẳn như ngày mưa nuScenes
# (wet = 1); mưa to hơn không làm đường "ướt hơn", cái tăng thêm là giọt mưa gần cảm biến và suy giảm α.
# ponytail: dạng bão hoà 1 - exp(-rate/WET_RSAT); WET_RSAT chọn theo lý thuyết, chưa khớp dữ liệu (nuScenes không ghi mm/h).
WET_RSAT = 4.0  # mm/h: 2 mm/h -> 0,39; 5 -> 0,71; 10 -> 0,92; 25 -> 1,00


def road_wetness(rate: float) -> float:
    return 1 - math.exp(-max(rate, 0) / WET_RSAT)


# Giọt mưa gần cảm biến: hiệu chỉnh theo mưa thật nuScenes trainval blob 06 (600 frame mưa / 200 khô của tập train, kiểm tra
# trên val; 200 cấu hình, chấm bằng tổng 6 khoảng cách phân bố điểm). Tốt nhất: 120 điểm ở 25 mm/h trong 1,5–4 m
# (cũ 3·mm/h trong 1,5–8 m). Tổng khoảng cách train/val: cũ 0,93/1,27, mới 0,90/1,25. Chi tiết: calib_rain_blob06.md.
CLUTTER_PER_MMH, CLUTTER_RMAX = 4.8, 4.0

# ponytail: tuyết, mọi hằng số đều ước đoán, chưa khớp dữ liệu thật. snow = cường độ quy ra nước (mm/h).
# Tầm nhìn V = SNOW_V1 / snow^SNOW_VEXP (m): 1 mm/h -> 1000 m, 2 -> 616, 5 -> 324, 10 -> 200; α = 3/V như sương.
# Bông tuyết to và sáng hơn giọt mưa nên thấy được xa hơn (tới SNOW_RMAX) và nhiều hơn; mặt đất phủ tuyết phản xạ mạnh,
# độ phủ bão hoà theo cường độ như độ ướt của mưa, intensity mặt đất nhân tới SNOW_GAIN khi phủ kín.
SNOW_V1, SNOW_VEXP = 1000.0, 0.7
SNOW_CLUTTER_PER_MMH, SNOW_RMAX = 60.0, 10.0
SNOW_GAIN, SNOW_RSAT = 2.5, 1.0


def margin(pts: np.ndarray, ground: np.ndarray | None = None) -> np.ndarray:
    R = np.maximum(np.linalg.norm(pts[:, :3], axis=1), 1.0)
    rank = np.argsort(np.argsort(pts[:, 3])) / max(len(pts) - 1, 1)  # hạng intensity: không phụ thuộc thang đo cảm biến
    m = (RHO_MIN + (1 - RHO_MIN) * rank) / RHO_MIN * (np.percentile(R, 99.5) / R) ** 2
    if ground is not None and ground.any():
        # Mặt đất bị quét ở góc sượt: cos(góc tới) ∝ 1/R nên P ∝ 1/R³, mốc là tầm xa nhất còn thấy mặt đất.
        rho = (RHO_MIN + (1 - RHO_MIN) * rank) / RHO_MIN
        m = np.where(ground, rho * (np.percentile(R[ground], 99.5) / R) ** 3, m)
    return m


def wet_ground_loss(intensity, ground, horizontal_range, wet, rng):
    ground_intensity = intensity[ground]
    rank = np.argsort(np.argsort(ground_intensity)) / max(len(ground_intensity) - 1, 1)
    mix = .5 * rank + .5 * rng.random(len(ground_intensity))
    chance = np.argsort(np.argsort(mix)) / max(len(mix) - 1, 1)
    probability = WET_LMAX * wet * (1 - np.exp(-np.maximum(horizontal_range[ground] - WET_R0, 0) / WET_S))
    lost = np.zeros(len(intensity), dtype=bool)
    lost[ground] = chance < probability
    return lost


# Sương: tán xạ ngược của màn sương (soft target), theo Hahner et al., "Fog Simulation on Real LiDAR Point Clouds"
# (ICCV 2021, code LiDAR_fog_sim). Công suất sương nhận được ở khoảng cách R:
#   P_soft(R) ∝ β · ∫ w(R − r) · ξ(r) · exp(−2αr) / r² dr
# w = xung sin² dài 2τ_H, ξ = vùng chồng lấn chùm phát/thu (0 dưới R1, 1 trên R2). Vật rắn: P_hard ∝ (ρ/π)·exp(−2αR)/R².
# So với vật như code gốc (fog_simulation.py): coi mọi vật có cùng hệ số phản xạ γ = 1e-6 nên tỉ số
#   P_soft / P_hard = (2/c)·I(R)·R²·π·β/γ / exp(−2αR)      (I tính theo m, 2/c đổi sang tích phân theo thời gian như gốc)
# chỉ phụ thuộc khoảng cách: vật càng xa càng dễ thua sương. Tia nào sương thắng thì điểm dời về đỉnh của P_soft
# (≈ 4,6–4,7 m, gần như không đổi theo tầm nhìn); sương dày chỉ kéo ngưỡng khoảng cách vào gần hơn. Hằng số lấy nguyên của LiDAR_fog_sim.
FOG_BETA_V = 0.046            # β = 0,046 / V (1/(m·sr)), MOR = V
FOG_TAU_H = 20e-9             # độ rộng nửa công suất của xung (s)
FOG_R1, FOG_R2 = 0.9, 1.0     # ξ(R) tăng tuyến tính từ 0 ở R1 tới 1 ở R2 (m)
FOG_GAMMA = 1e-6              # hệ số phản xạ quy ước của vật rắn trong LiDAR_fog_sim
# Bản 2 (12/12/2026), khớp với sương thật Seeing Through Fog (HDL-64, nửa khớp; docs/fog-validation/02_SUA_MO_HINH.md):
# sương thật làm mất điểm trên vật ngay trong 50 m và không có đám điểm tán xạ ngược ở ~4,6 m như mô hình Hahner dự đoán.
FOG_JITTER = 1.5             # ponytail: biên độ từng điểm nhân e^(FOG_JITTER·z), z chuẩn tắc; mép lưới khớp (0–1,5)
FOG_NOISE = 0.0              # ngưỡng phát hiện 1 + FOG_NOISE·100/V (nền nhiễu của sương); khớp ra 0
FOG_BACKSCATTER = False      # dời điểm về đỉnh tiếng vọng sương; dữ liệu thật không ủng hộ nên tắt


def fog_profile(alpha: float, dr: float = 0.02, rmax: float = 20.0):
    """(R, I): I(R) = ∫ w(R − r) ξ(r) exp(−2αr) / r² dr, w có đỉnh 1 (đơn vị m⁻¹). Tiếng vọng sương = β·I(R)."""
    R = np.arange(dr, rmax, dr)
    L = 3e8 * FOG_TAU_H                         # xung dài 2τ_H theo thời gian = cτ_H theo khoảng cách
    w = np.sin(np.pi * np.arange(0, L, dr) / L) ** 2
    g = np.clip((R - FOG_R1) / (FOG_R2 - FOG_R1), 0, 1) * np.exp(-2 * alpha * R) / R ** 2
    return R, np.convolve(g, w)[: len(R)] * dr


def attenuate(pts, alpha, rng, ground=None, wet=0.0, scatter=0.0, clutter=0, beta=0.0, jitter=0.0, floor=1.0,
              clutter_rmax=CLUTTER_RMAX):
    """Trả point cloud mới. beta > 0 = hệ số tán xạ ngược của sương (1/(m·sr)), so tiếng vọng sương với vật theo từng tia;
    scatter = (cũ, chỉ để so sánh) tỉ lệ điểm mất biến thành điểm gần theo phân bố mũ; clutter = số điểm giọt mưa.
    jitter = độ lệch log-chuẩn của biên độ từng điểm; floor = ngưỡng phát hiện (sương; mưa giữ 0 và 1).

    wet ∈ [0, 1] = độ ướt mặt đường; 1 tái hiện ngày mưa của nuScenes. Mặt đường ướt phản xạ gương nên điểm mặt đất
    mất dần theo khoảng cách (góc tới càng sượt càng mất), điểm tối mất trước, điểm còn lại tối đi.
    """
    pts = pts.copy()
    R = np.maximum(np.linalg.norm(pts[:, :3], axis=1), 1e-6)
    t = np.exp(-2 * alpha * R)
    snr = margin(pts, ground) * t
    if jitter > 0:
        snr = snr * np.exp(jitter * rng.standard_normal(len(pts)))
    lost = snr < floor
    if ground is not None and wet > 0 and ground.any():
        rxy = np.hypot(pts[:, 0], pts[:, 1])
        lost |= wet_ground_loss(pts[:, 3], ground, rxy, wet, rng)
    # nhiễu khoảng cách tăng khi SNR giảm (LISA: σ ∝ 1/sqrt(SNR)), bão hoà 2 cm
    pts[:, :3] *= (1 + rng.normal(0, 0.02, len(pts)) / np.sqrt(np.maximum(snr, 1)) / R)[:, None]
    pts[:, 3] *= t
    if ground is not None and wet > 0:
        pts[ground, 3] *= 1 - WET_DIM * wet
    near = lost & (rng.random(len(pts)) < scatter)
    # (cũ) điểm tán xạ ngược kéo về gần theo phân bố mũ trung bình 1/(2α): sai với lý thuyết khi sương mỏng, chỉ giữ để so.
    r_new = np.clip(rng.exponential(1 / (2 * alpha), near.sum()), 1.5, R[near])
    pts[near, :3] *= (r_new / R[near])[:, None]
    pts[near, 3] = pts[:, 3].min()
    if beta > 0 and len(pts):
        # Như LiDAR_fog_sim: sương thắng khi P_soft > P_hard của chính tia đó (tỉ số ở chú thích FOG_GAMMA).
        Rp, I = fog_profile(alpha)
        ratio = (2 / 3e8) * I.max() * R ** 2 * np.pi * beta / FOG_GAMMA / t
        fog = (ratio > 1) & (R > Rp[I.argmax()])  # sương chỉ nằm trước vật
        # Vị trí: đỉnh của I(R); ponytail: rải theo chính đường I(R) trong vùng I ≥ ½ đỉnh để thành đám mây thay vì vỏ cầu mỏng.
        sel = I >= 0.5 * I.max()
        r_fog = rng.choice(Rp[sel], fog.sum(), p=I[sel] / I[sel].sum()) + rng.uniform(-0.01, 0.01, fog.sum())
        pts[fog, :3] *= (r_fog / np.linalg.norm(pts[fog, :3], axis=1).clip(1e-6))[:, None]
        pts[fog, 3] = pts[:, 3].min()  # ρ tương đương của màn sương ≈ π·β·R²·I < 0,05: tối nhất cảnh
        near |= fog
    out = pts[~lost | near]
    if clutter:  # giọt mưa gần cảm biến: mượn hướng tia của điểm bất kỳ, đặt ở 1,5–CLUTTER_RMAX m
        src = pts[rng.integers(0, len(pts), clutter)].copy()
        r = np.linalg.norm(src[:, :3], axis=1)
        src[:, :3] *= (rng.uniform(1.5, clutter_rmax, clutter) / np.maximum(r, 1e-6))[:, None]
        src[:, 3] = pts[:, 3].min()
        out = np.vstack([out, src])
    return out


# ponytail: bụi nước là khối hộp sau đuôi xe với mật độ giảm dần, chưa khớp dữ liệu thật (SemanticSpray là nguồn để khớp).
SPRAY_LEN, SPRAY_H, SPRAY_SIDE = 7.0, 1.3, 0.3   # dài sau đuôi xe, cao từ đáy hộp, rộng thêm mỗi bên (m)
SPRAY_SIGMA, SPRAY_FADE = 0.35, 3.0              # hệ số tán xạ (1/m) khi spray = 1; độ dài giảm mật độ sau đuôi xe (m)


def spray_points(pts, boxes, rng, strength: float, *, origins=None, directions=None, susceptible=None):
    """Bụi nước sau xe đang chạy trên đường ướt. Trả (points, số điểm bụi).

    Không thêm tia mới: tia nào của scene xuyên qua khối bụi sau đuôi xe thì có xác suất dội lại sớm từ trong khối đó
    (điểm trượt dọc tia về gần cảm biến, intensity thấp). Vì thế bụi cũng che bớt chính chiếc xe và vật phía sau nó.
    Xe có cờ moving = False (đang đỗ) thì không có bụi; thiếu cờ thì coi như đang chạy.
    """
    pts = pts.copy()
    relative = pts[:, :3] if origins is None else pts[:, :3] - origins
    R = np.maximum(np.linalg.norm(relative, axis=1), 1e-6)
    dirs = relative / R[:, None] if directions is None else directions
    n_spray, dim = 0, pts[:, 3].min() if len(pts) else 0.0
    for b in boxes:
        if b["label"].lower() not in VEHICLES or not b.get("moving", True):
            continue
        c, s = math.cos(b["yaw"]), math.sin(b["yaw"])
        half = np.array([SPRAY_LEN / 2, b["width"] / 2 + SPRAY_SIDE, SPRAY_H / 2])
        back = b["length"] / 2 + SPRAY_LEN / 2  # tâm khối bụi lùi sau tâm xe
        centre = np.array([b["x"] - back * c, b["y"] - back * s, b["z"] - b["height"] / 2 + SPRAY_H / 2])
        # tia trong hệ của khối bụi (trục x = hướng đầu xe), rồi cắt tia với hộp bằng phương pháp slab
        if origins is None:
            o = np.array([-centre[0] * c - centre[1] * s, centre[0] * s - centre[1] * c, -centre[2]])
        else:
            origin = origins - centre
            o = np.column_stack((origin[:,0]*c+origin[:,1]*s, -origin[:,0]*s+origin[:,1]*c, origin[:,2]))
        d = np.column_stack([dirs[:, 0] * c + dirs[:, 1] * s, -dirs[:, 0] * s + dirs[:, 1] * c, dirs[:, 2]])
        d = np.where(np.abs(d) < 1e-9, 1e-9, d)
        t1, t2 = (-half - o) / d, (half - o) / d
        tn, tf = np.maximum(np.minimum(t1, t2).max(1), 0), np.minimum(np.maximum(t1, t2).min(1), R)
        path = tf - tn  # đoạn tia nằm trong khối bụi, trước khi chạm điểm đang có
        r_new = tn + rng.random(len(pts)) * np.maximum(path, 0)
        behind = half[0] - (o[...,0] + d[:, 0] * r_new)  # khoảng cách từ điểm bụi tới đuôi xe
        p = (1 - np.exp(-SPRAY_SIGMA * strength * np.maximum(path, 0))) * np.exp(-np.maximum(behind, 0) / SPRAY_FADE)
        take = (path > 0) & (rng.random(len(pts)) < p)
        if susceptible is not None:
            take &= susceptible
        shifted = dirs[take] * r_new[take, None]
        if origins is not None:
            shifted += origins[take]
        pts[take, :3], pts[take, 3], R[take] = shifted, dim, r_new[take]
        n_spray += int(take.sum())
    return pts, n_spray


RING_DEG = 1.33  # ponytail: bộ không có cột ring thì chia vòng quét theo góc ngẩng, bước 1,33° như HDL-32E của nuScenes


def sensor_fault(pts, rng, rings=0, sector=0.0, ghosts=0):
    """Lỗi cảm biến, không phải thời tiết. Trả (points, params).

    rings: số vòng quét chết (mất hẳn điểm của vòng đó); sector: góc phương vị (độ) bị che kín ở mặt kính cảm biến (bùn,
    lá, nhãn dán), không có điểm nào; ghosts: số điểm ma do nhiễu chéo với LiDAR khác, mượn hướng của tia có thật và đặt ở
    khoảng cách ngẫu nhiên trước bề mặt thật, intensity thấp.
    ponytail: ba tham số chưa khớp với dữ liệu lỗi thật; dùng làm phép thử chịu lỗi, không phải mô phỏng đã kiểm chứng.
    """
    R = np.maximum(np.linalg.norm(pts[:, :3], axis=1), 1e-6)
    ring = pts[:, 4].astype(int) if pts.shape[1] >= 5 else np.round(np.degrees(np.arcsin(pts[:, 2] / R)) / RING_DEG).astype(int)
    ids = np.unique(ring)
    dead = np.sort(rng.choice(ids, min(int(rings), len(ids)), replace=False)) if rings else np.array([], int)
    keep = ~np.isin(ring, dead)
    at = float(rng.uniform(-180, 180))
    if sector > 0:
        az = np.degrees(np.arctan2(pts[:, 1], pts[:, 0]))
        keep &= np.abs((az - at + 180) % 360 - 180) > sector / 2
    out = pts[keep]
    if ghosts and len(out):
        src = out[rng.integers(0, len(out), int(ghosts))].copy()
        r = np.linalg.norm(src[:, :3], axis=1)
        src[:, :3] *= (rng.uniform(1.5, np.maximum(r, 1.6)) / np.maximum(r, 1e-6))[:, None]
        src[:, 3] = out[:, 3].min()
        out = np.vstack([out, src])
    return out, {"model": "sensor", "dead_rings": dead.tolist(), "sector_deg": float(sector),
                 "sector_at_deg": round(at, 1) if sector > 0 else None, "ghosts": int(ghosts)}


def simulate(pts, boxes, model, rng, v=100.0, rate=10.0, p=0.3, alpha_scale=1.0, rain_model="lisa", wet=None, spray=0.0,
             rings=0, sector=0.0, ghosts=0, snow=2.0):
    """Áp một điều kiện thời tiết (hoặc lỗi cảm biến, model = "sensor") lên một frame. Trả (points, params).
    spray ∈ [0, 1]: bụi nước sau xe, chỉ cho mưa. rings, sector, ghosts: chỉ cho "sensor". snow: mm/h quy ra nước, chỉ cho "snow".

    wet = None: độ ướt mặt đường tự suy ra từ cường độ mưa (road_wetness); truyền số 0–1 để đặt tay.
    """
    if model == "sensor":
        return sensor_fault(pts, rng, rings, sector, ghosts)
    if model == "naive":
        out = pts[rng.random(len(pts)) >= p].copy()
        out[:, :3] += rng.normal(0, 0.02, (len(out), 3))
        return out, {"model": "naive", "drop": p}
    ground = np.abs(Ground(pts, boxes).h) < 0.15
    if model == "fog":
        alpha = 3.0 / v * alpha_scale
        beta = FOG_BETA_V / v if FOG_BACKSCATTER else 0.0
        return (attenuate(pts, alpha, rng, ground, beta=beta, jitter=FOG_JITTER, floor=1 + FOG_NOISE * 100 / v),
                {"model": "fog", "visibility_m": v, "alpha": round(alpha, 5), "beta": round(beta, 6)})
    if model == "snow":
        alpha = 3.0 / (SNOW_V1 / max(snow, 0.1) ** SNOW_VEXP) * alpha_scale
        cover = 1 - math.exp(-max(snow, 0) / SNOW_RSAT)
        lit = pts.copy()
        lit[ground, 3] *= 1 + (SNOW_GAIN - 1) * cover   # sáng lên trước khi suy giảm: mặt đất phủ tuyết cũng khó mất điểm hơn
        # ponytail: mượn độ lệch biên độ từng điểm của sương bản 2 (đã khớp với sương thật STF); với tuyết chưa kiểm chứng
        out = attenuate(lit, alpha, rng, ground, clutter=int(round(SNOW_CLUTTER_PER_MMH * snow)), clutter_rmax=SNOW_RMAX,
                        jitter=FOG_JITTER)
        return out, {"model": "snow", "snow_mm_h": snow, "alpha": round(alpha, 5), "cover": round(cover, 3), "calibrated": False}
    n_spray = 0
    if spray > 0:
        pts, n_spray = spray_points(pts, boxes, rng, spray)
        ground = np.abs(Ground(pts, boxes).h) < 0.15
    if wet is None:
        wet = road_wetness(rate)
    alpha = rain_alpha(rate, rain_model) * alpha_scale
    out = attenuate(pts, alpha, rng, ground, wet, scatter=0.0, clutter=int(round(CLUTTER_PER_MMH * rate)))
    return out, {"model": "rain", "rate_mm_h": rate, "alpha": round(alpha, 5), "rain_model": rain_model,
                 "wetness": round(wet, 3), "spray": spray, "spray_points": n_spray}


def apply(ds, out: Path, seed: int, tick=None, **kw) -> dict:
    (out / "points").mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    frames, n_before, n_after, n_drop = {}, 0, 0, 0
    manifest = (out / "manifest.jsonl").open("w")
    for fid, fr in sorted(ds["frames"].items()):
        pts = read_pts(ds, fr)
        if tick:
            tick()
        new, params = simulate(pts, fr["boxes"], rng=rng, **kw)
        # failure mode bắt buộc xử lý: "synthetic làm mất đối tượng nhưng vẫn giữ label"
        boxes, dropped = recount(new, fr["boxes"])
        tag = params["model"] + str(params.get("visibility_m", params.get("rate_mm_h", params.get("snow_mm_h", params.get("drop", "")))))
        new_id, rel = f"{fid}__{tag}", f"points/{fid}__{tag}.bin"
        new.astype(np.float32).tofile(out / rel)
        frames[new_id] = dict(fr, bin=rel, boxes=boxes, dropped=fr.get("dropped", []) + dropped, source="synthetic",
                              weather=params, parent=fr.get("parent", fid),
                              parent_bin=fr.get("parent_bin", str((ds["_root"] / fr["bin"]).resolve())),
                              parent_dim=fr.get("parent_dim", fr.get("dim", 4)))
        if fr.get("seg") and not fr.get("parent_seg"):
            frames[new_id]["parent_seg"] = frames[new_id].pop("seg")
        n_before, n_after, n_drop = n_before + len(pts), n_after + len(new), n_drop + len(dropped)
        manifest.write(json.dumps({"scene": new_id, "from": fid, "generator": "lidar-scene-studio/weather.py", "version": VERSION,
                                   "seed": seed, "weather": params, "points": [len(pts), len(new)],
                                   "labels_dropped_zero_points": len(dropped),
                                   "labels_sparse": sum(b["n_pts"] < MIN_PTS for b in boxes)}) + "\n")
    manifest.close()
    stats = {"scenes": len(frames), "points_kept": round(n_after / max(n_before, 1), 3), "labels_dropped": n_drop}
    save_ds({"name": ds.get("name", "ds") + "-weather", "stats": stats, "frames": frames,
             **{k: ds[k] for k in META_KEYS if k in ds}}, out / "dataset.json")
    return stats


SWEEP = ([("naive", {"p": p}) for p in (0.1, 0.3, 0.5)]
         + [("fog", {"v": v}) for v in (600, 300, 150, 100, 50)]
         + [("rain", {"rate": r}) for r in (2, 10, 25, 50)]
         + [("rain", {"rate": 25, "rain_model": "goodin"})]
         + [("snow", {"snow": s}) for s in (1, 5, 10)])


def stress(ds, out: Path, seed: int):
    """Với từng mức thời tiết: bao nhiêu % nhãn thật còn ≥ MIN_PTS điểm, theo khoảng cách.

    Dùng để (1) quyết định nhãn nào còn đáng giữ khi sinh dữ liệu thời tiết, (2) chọn mức đủ khó mà chưa xoá
    hết vật, (3) thấy naive khác mô hình phụ thuộc khoảng cách ở đâu.
    """
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    bins = (0, 10, 20, 30, 40, 60)
    acc = defaultdict(lambda: [0, 0])  # (điều kiện, bin) -> [sống, tổng]
    kept = defaultdict(list)
    for fr in ds["frames"].values():
        pts = read_pts(ds, fr)
        base = [b for b in fr["boxes"] if in_box(pts, b).sum() >= MIN_PTS]
        for model, kw in SWEEP:
            name = model + "_" + "_".join(str(v) for v in kw.values())
            new, _ = simulate(pts, fr["boxes"], model, rng, **kw)
            kept[name].append(len(new) / len(pts))
            for b in base:
                k = int(np.searchsorted(bins, rng_m(b), "right")) - 1
                if k < len(bins) - 1:
                    acc[(name, k)][0] += in_box(new, b).sum() >= MIN_PTS
                    acc[(name, k)][1] += 1
    names = list(kept)
    with (out / "label_survival.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["condition", "points_kept"] + [f"{bins[i]}-{bins[i + 1]}m" for i in range(len(bins) - 1)] + ["n_labels"])
        for nm in names:
            cells = [acc[(nm, i)] for i in range(len(bins) - 1)]
            w.writerow([nm, round(float(np.mean(kept[nm])), 3)]
                       + [round(s / t, 2) if t else "" for s, t in cells] + [sum(t for _, t in cells)])
    return out / "label_survival.csv"


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["apply", "stress"])
    ap.add_argument("--ds", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--model", choices=["naive", "fog", "rain", "snow", "sensor"], default="fog")
    ap.add_argument("--snow", type=float, default=2.0, help="snow: cường độ quy ra nước (mm/h); chưa hiệu chỉnh")
    ap.add_argument("--v", type=float, default=100, help="fog: tầm nhìn (m)")
    ap.add_argument("--rate", type=float, default=10, help="rain: cường độ (mm/h)")
    ap.add_argument("--p", type=float, default=0.3, help="naive: tỉ lệ bỏ điểm")
    ap.add_argument("--rain-model", choices=["lisa", "goodin"], default="lisa")
    ap.add_argument("--alpha-scale", type=float, default=1.0, help="núm hiệu chỉnh α theo dữ liệu mưa thật")
    ap.add_argument("--wet", type=float, default=None,
                    help="rain: độ ướt mặt đường 0–1 (1 = như ngày mưa của nuScenes); bỏ trống = tự suy từ --rate")
    ap.add_argument("--spray", type=float, default=0.0, help="rain: bụi nước sau xe đang chạy, 0–1 (0 = tắt)")
    ap.add_argument("--rings", type=int, default=0, help="sensor: số vòng quét chết")
    ap.add_argument("--sector", type=float, default=0.0, help="sensor: góc phương vị bị che kín (độ)")
    ap.add_argument("--ghosts", type=int, default=0, help="sensor: số điểm ma do nhiễu chéo")
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()
    ds = load_ds(a.ds)
    if a.cmd == "stress":
        path = stress(ds, a.out, a.seed)
        print(path.read_text())
    else:
        print(json.dumps(apply(ds, a.out, a.seed, model=a.model, v=a.v, rate=a.rate, p=a.p,
                               alpha_scale=a.alpha_scale, rain_model=a.rain_model, wet=a.wet, spray=a.spray,
                               rings=a.rings, sector=a.sector, ghosts=a.ghosts, snow=a.snow), ensure_ascii=False))
