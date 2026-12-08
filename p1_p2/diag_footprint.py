"""Vẽ footprint các hộp lên bản đồ (BEV, hệ cảm biến) để xem vị trí bị loại "ngoài vùng lái được"
là do bản đồ/tọa độ lệch hay thân xe lấn ra khỏi đường thật.
Nền: vùng lái được (xám), vỉa hè + vạch qua đường (xám nhạt), bãi đỗ (xanh), điểm mặt đường LiDAR (chấm).
Hộp thật: viền xám; hộp chèn (--boxes, JSON có "boxes" như kết quả /api/play): đỏ nếu có góc ra ngoài vùng lái được, xanh nếu nằm trong.
Chạy (từ p1_p2/): python diag_footprint.py --project ../source-tool/lidar-scene-studio --ds nusc.json --frame <id> [--boxes play.json] --out fp.png"""
import argparse, json, sys
from pathlib import Path

import numpy as np

p = argparse.ArgumentParser()
p.add_argument('--project', type=Path, required=True)
p.add_argument('--ds', default='nusc.json')
p.add_argument('--frame', required=True)
p.add_argument('--boxes', type=Path, help='JSON có khoá "boxes" (vd. kết quả /api/play); hộp có "syn" hoặc "synthetic" là hộp chèn')
p.add_argument('--out', type=Path, default=Path('footprint.png'))
p.add_argument('--range', type=float, default=50.)
a = p.parse_args()
sys.path.insert(0, str(a.project.resolve()))
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import core, maps
from p2_ground import carpark_geometry

ds = core.load_ds(a.project / 'data' / a.ds)
fr = ds['frames'][a.frame]
assert ds.get('map_root') and fr.get('pose') and fr.get('location'), 'frame cần pose + location + map_root'
root = core._abs(ds, ds['map_root'])
R, t = np.asarray(fr['pose']['R']), np.asarray(fr['pose']['t'])


def local(xy):
    """Toàn cục -> hệ cảm biến (mặt đường ở z = -SENSOR_H, như maps.to_global)."""
    q = np.c_[xy, np.full(len(xy), t[2] - maps.SENSOR_H)]
    return ((q - t) @ R)[:, :2]


fig, ax = plt.subplots(figsize=(10, 10))
m = maps.load(str(root), fr['location'])
for key, color in (('walk', '#e6e6e6'), ('road', '#c4c8cc')):
    for ext, holes, lo, hi in m[key]:
        if (hi < t[:2] - 80).any() or (lo > t[:2] + 80).any():
            continue
        ax.fill(*local(ext).T, color=color, lw=0)
        for h in holes:
            ax.fill(*local(h).T, color='white', lw=0)
for ext, holes, lo, hi, _ in carpark_geometry(root / 'expansion' / f"{fr['location']}.json"):
    if not ((hi < t[:2] - 80).any() or (lo > t[:2] + 80).any()):
        ax.fill(*local(ext).T, color='#9ecae1', alpha=.6, lw=0)
pts = core.read_pts(ds, fr)
g = core.ground(ds, fr, pts, fr['boxes'])
gp = pts[np.abs(g.h) <= .3]
ax.scatter(gp[:, 0], gp[:, 1], s=.2, c='#555555', alpha=.4)

road = m['road']
boxes = json.loads(a.boxes.read_text(encoding='utf-8'))['boxes'] if a.boxes else fr['boxes']
outside = 0
for b in boxes:
    c = core.corners(b)
    ring = np.vstack([c, c[:1]])
    if b.get('syn') or b.get('synthetic'):
        u = np.linspace(-.5, .5, 5)
        grid = np.array([(x, y) for x in u for y in u]) * [b['length'], b['width']]
        cy, sy = np.cos(b['yaw']), np.sin(b['yaw'])
        inside = maps._inside(road, maps.to_global(fr['pose'], grid @ np.array([[cy, sy], [-sy, cy]]) + [b['x'], b['y']]))
        bad = not bool(np.all(inside))
        outside += bad
        ax.plot(*ring.T, color='#d62728' if bad else '#2ca02c', lw=2)
        ax.plot([b['x'], b['x'] + cy * b['length'] / 2], [b['y'], b['y'] + sy * b['length'] / 2], color='k', lw=1)
    else:
        ax.plot(*ring.T, color='#7f7f7f', lw=.8)
ax.plot(0, 0, marker='^', color='k')
ax.set_xlim(-a.range, a.range); ax.set_ylim(-a.range, a.range); ax.set_aspect('equal')
ax.set_title(f"{fr.get('group')} {a.frame[:8]} | hộp chèn ngoài vùng lái được: {outside}")
fig.savefig(a.out, dpi=110, bbox_inches='tight')
print(a.out, 'outside', outside)
