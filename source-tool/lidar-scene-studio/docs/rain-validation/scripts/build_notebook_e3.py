import json
cells = []
def md(s): cells.append({"cell_type": "markdown", "metadata": {}, "source": s.strip("\n")})
def code(s): cells.append({"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [], "source": s.strip("\n")})
rd = lambda f: open(f, encoding="utf-8").read()
md("""
# N3-08C · E3 bổ sung: mưa giả so với nhiễu Gauss (CPU, khoảng 30–40 phút)

Câu hỏi: mưa giả có giống mưa thật hơn **nhiễu ngẫu nhiên** không, chứ không chỉ hơn "không mưa"?
Cùng thước đo (6 thành phần, 2 thành phần Wasserstein intensity), cùng 200 frame khô / 600 frame mưa mỗi tập, cùng seed với bước ablation 04/12 (blob 06, Boston).
So: không mưa / mưa giả đã chốt / nhiễu Gauss theo câu chữ đề bài (bỏ đều p% + nhiễu 2 cm, p chọn trên train) / nhiễu ngẫu nhiên cùng ngân sách điểm.

**Cài đặt:** Accelerator = None (CPU), Internet = On. Không cần input. Bấm **Save Version → Save & Run All**, tắt máy được.
""")
code("""
import os, subprocess, sys, time, json
!pip install -q nuscenes-devkit 2>&1 | tail -1
TOOLS, DATA, OUT = '/kaggle/tmp/tools', '/kaggle/tmp/nusc', '/kaggle/working/e3'
for d in (TOOLS, DATA, OUT): os.makedirs(d, exist_ok=True)
META_URL = 'https://d36yt3mvayqw5m.cloudfront.net/public/v1.0/v1.0-trainval_meta.tgz'
BLOB_URL = 'https://d36yt3mvayqw5m.cloudfront.net/public/v1.0/v1.0-trainval06_blobs.tgz'
""")
md("## Code: weather.py + core.py của nhánh khai/rain-clutter-calib (mưa đã chốt), script đo")
for f in ("weather.py", "core.py", "rain_calib.py", "ablate_points.py", "e3_gaussian.py", "stream_extract.py"):
    code(f"%%writefile /kaggle/tmp/tools/{f}\n" + rd(f))
code("""
out = subprocess.run([sys.executable, '-c', 'import sys; sys.path.insert(0, "/kaggle/tmp/tools"); import weather as W; print(W.CLUTTER_PER_MMH)'], capture_output=True, text=True)
print(out.stdout, out.stderr[-800:]); assert '4.8' in out.stdout
""")
md("## Tải metadata + keyframe LIDAR_TOP của blob 06 (~15 phút)")
code("""
t0 = time.time()
if not os.path.exists(f'{DATA}/v1.0-trainval/scene.json'):
    subprocess.run(f'curl -sL --retry 3 "{META_URL}" | tar -xz -C {DATA}', shell=True, check=True)
sd = json.load(open(f'{DATA}/v1.0-trainval/sample_data.json'))
kf = sorted(d['filename'] for d in sd if d['is_key_frame'] and '/LIDAR_TOP/' in d['filename']); del sd
open(f'{TOOLS}/wanted.txt', 'w').write('\\n'.join(kf) + '\\n')
p = subprocess.run(f'set -o pipefail; curl -sL --retry 3 "{BLOB_URL}" | python3 {TOOLS}/stream_extract.py {TOOLS}/wanted.txt {DATA}',
                   shell=True, executable='/bin/bash', capture_output=True, text=True)
print(p.stdout[-500:], p.stderr[-1500:], f'{time.time() - t0:.0f} s'); assert p.returncode == 0
""")
md("## Chạy E3")
code("""
t0 = time.time()
p = subprocess.run([sys.executable, f'{TOOLS}/e3_gaussian.py', DATA, TOOLS, OUT], capture_output=True, text=True)
print(f'mã {p.returncode}, {time.time() - t0:.0f} s'); print(p.stdout[-4000:], p.stderr[-3000:])
assert p.returncode == 0
""")
md("## Kết quả (tổng khoảng cách giả–thật, nhỏ hơn = giống mưa thật hơn)")
code("""
import csv  # không dùng pandas: pip nuscenes-devkit hạ numpy làm pandas của Kaggle lỗi import
rows = list(csv.DictReader(open(f'{OUT}/e3_gaussian.csv')))
cols = ['split', 'config', 'total', 'all', 'ground', 'box', 'int_g', 'int_o', 'clutter', 'chon_tren_train']
print('  '.join(f'{c:>12}' for c in cols))
for r in rows: print('  '.join(f'{r[c]:>12}' for c in cols))
v = {r['config']: float(r['total']) for r in rows if r['split'] == 'val'}
g = next(r for r in rows if r['split'] == 'val' and r['chon_tren_train'] == '1')
print()
print(f"Kiểm tra khớp ablation 04/12 (val): không mưa {v['khong_mua']:.3f} (cũ 2.782) | mưa giả {v['mua_gia']:.3f} (cũ 1.255)")
print(f"VAL: không mưa {v['khong_mua']:.3f} | Gauss ({g['config']}, chọn trên train) {float(g['total']):.3f} | "
      f"ngẫu nhiên cùng ngân sách {v['ngau_nhien_cung_ngan_sach']:.3f} | mưa giả {v['mua_gia']:.3f}")
""")
nb = {"cells": cells, "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
      "language_info": {"name": "python"}, "kaggle": {"accelerator": "none", "isInternetEnabled": True, "isGpuEnabled": False}},
      "nbformat": 4, "nbformat_minor": 4}
json.dump(nb, open("N3-08C_E3_gaussian_KAGGLE.ipynb", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(len(cells), "cells")
