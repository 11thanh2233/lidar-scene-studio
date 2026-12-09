"""Dựng notebook Kaggle train mưa + sương (N3-08C). Chỉ cần python3 (stdlib).

python3 build_train.py <thư mục source-tool/lidar-scene-studio> <file .ipynb ra>
Nhúng nguyên code của nhánh (git HEAD) vào notebook bằng %%writefile, vì repo private nên Kaggle không clone được.
"""
import json, os, subprocess, sys

SRC, OUT = sys.argv[1], sys.argv[2]
FILES = ["core.py", "nd.py", "maps.py", "mesh.py", "insert.py", "weather.py", "adapters.py", "trainexp.py", "pillarnet.py"]
try:
    HEAD = subprocess.run(["git", "-C", SRC, "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    BRANCH = subprocess.run(["git", "-C", SRC, "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True).stdout.strip()
except Exception:
    HEAD = BRANCH = "?"

cells = []
def md(s): cells.append({"cell_type": "markdown", "metadata": {}, "source": s.strip("\n")})
def code(s): cells.append({"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [], "source": s.strip("\n")})

md(r"""
# N3-08C · Train mưa + sương, lượt 2b: chạy nốt seed 3 (A s3, W s3) sau lỗi CUDA

Dùng đúng thí nghiệm `weather` của `trainexp.py` + `pillarnet.py` trong repo (code nhánh `""" + BRANCH + "` @ `" + HEAD + r"""`, đã có mưa hiệu chỉnh và sương sửa theo LiDAR_fog_sim).

**Lượt 1** (chỉ blob 06, 22 scene train): mưa thật xe +0,015, người +0,018 (cả 3 seed), mAP4 +0,009 (2/3 seed, xe tải dao động); sương/mưa mô phỏng hơn cả 3 seed. Lượt 2 chỉ đổi: **data train lớn hơn** (mọi scene Boston của blob 01–06) và **20000 bước**; báo thêm mAP3 (xe, xe tải, người) bên cạnh mAP4.

**Lượt 2b:** bản lượt 2 dừng ở A s3 bước ~10000 vì lỗi `scatter gather kernel index out of bounds` trong `pillarnet.targets`: tâm hộp sát mép ±40 m, với numpy 2 phép `(x + R) / 0,4` tính ở float32 làm tròn thành đúng 200, nên chỉ số ô vượt lưới 200×200. Sửa tối thiểu ngay trong notebook (không đổi code repo): kẹp chỉ số ô về [0, 199]. Mọi mẫu khác không đổi. 4 lượt đã xong (A/W seed 1, 2) lấy lại `res.json` từ output của lượt 2 (thêm làm Input), chỉ train A s3 và W s3 trên cùng gói dữ liệu (sinh lại, cùng seed).

**Dữ liệu:** nuScenes trainval **blob 01–06, chỉ scene Boston**. Scene có chữ "rain" trong mô tả là mưa thật, còn lại là khô.
**Hai nhánh, cùng số bước, cùng seed, cùng frame nền:**
- **A**: chỉ scene khô thật.
- **W**: mỗi frame có 50% khả năng được thay bằng chính frame đó phủ **mưa (2–50 mm/h) hoặc sương (tầm nhìn 30–200 m)** mô phỏng.

**Tập thử (không frame nào vào train):**
- `test_real`: scene khô giữ lại. W không được tụt.
- `test_rain_real`: **mọi scene mưa thật**. Đây là câu hỏi chính.
- `test_rain_syn` / `test_fog_syn`: test_real phủ mưa 25 mm/h / sương 50 m.

nuScenes không có sương thật, nên kết luận về sương chỉ dựa trên sương mô phỏng.

**Tiêu chí:** 3 seed × 2 nhánh. Chỉ coi là cải thiện khi **cả 3 seed W − A cùng dấu dương** (luật của lead). Bảng cuối có từng seed.

**Cài đặt Kaggle:** Accelerator **GPU T4 x2** (hoặc P100), Internet **on**, rồi **Save Version → Save & Run All**.
Thời gian ước tính: khoảng 1,3 giờ lấy dữ liệu và đóng gói, cộng 2 lượt train (mỗi lượt khoảng 55 phút), tổng khoảng 3–3,5 giờ. **Trước khi chạy: Add Input → Your Work → notebookb1a4ccbd4f (output của lượt 2).**
Kết quả nằm trong `/kaggle/working/runs_wx/` (`report.md`, `summary_wx.csv`, `res.json` từng lượt) và file zip.
""")

code(r"""
import os, sys, json, time, subprocess, glob
META_URL = 'https://d36yt3mvayqw5m.cloudfront.net/public/v1.0/v1.0-trainval_meta.tgz'
BLOB_URL = 'https://d36yt3mvayqw5m.cloudfront.net/public/v1.0/v1.0-trainval{:02d}_blobs.tgz'
BLOBS = [1, 2, 3, 4, 5, 6]
LOC = 'boston'                     # chỉ lấy scene Boston (mưa thật của nuScenes ở Boston là mưa ban ngày, như lượt 1)
CODE = '/kaggle/tmp/lss'            # code của repo
DATA = '/kaggle/tmp/nuscenes'       # meta + keyframe LiDAR của blob 06
PACK = '/kaggle/tmp/pack_wx'        # gói do trainexp.py weather sinh ra
RUNS = '/kaggle/working/runs_wx'    # kết quả (được Kaggle lưu lại)
STEPS = 20000                       # lượt 1: 12000; data lớn hơn nhiều nên tăng
SEEDS = [1, 2, 3]
ARMS = ['A', 'W']
PROCS = max(2, os.cpu_count() or 2)
for d in (CODE, DATA, RUNS):
    os.makedirs(d, exist_ok=True)
print('CPU:', os.cpu_count(), '| python', sys.version.split()[0])
subprocess.run('nvidia-smi --query-gpu=name,memory.total --format=csv', shell=True)
""")

md("## 1. Code của repo (nhánh `" + BRANCH + "` @ `" + HEAD + "`)")
for f in FILES:
    src = open(os.path.join(SRC, f), encoding="utf-8").read()
    code("%%writefile /kaggle/tmp/lss/" + f + "\n" + src)

code(r"""
# Sửa lỗi chỉ số ô ở mép lưới (xem đầu notebook). Chỉ đổi đúng một dòng của pillarnet.targets.
src = open(f'{CODE}/pillarnet.py', encoding='utf-8').read()
old = '        i, j = int(cx), int(cy)\n'
new = '        i, j = min(int(cx), H - 1), min(int(cy), H - 1)  # numpy 2: (x + R) / 0,4 ở float32 có thể làm tròn thành H\n'
assert src.count(old) == 1, 'không tìm thấy dòng cần sửa'
open(f'{CODE}/pillarnet.py', 'w', encoding='utf-8').write(src.replace(old, new))
print('đã sửa pillarnet.targets')
assert len(glob.glob('/kaggle/input/**/runs_wx/*/res.json', recursive=True)) >= 4, 'chưa thêm output của lượt 2 làm Input (Add Input → Your Work → notebookb1a4ccbd4f)'
""")
code(r"""
# Kiểm tra nhanh: đúng bản mưa đã hiệu chỉnh và sương mới
chk = subprocess.run([sys.executable, '-c',
    'import sys; sys.path.insert(0, "/kaggle/tmp/lss"); import weather as W, numpy as np; '
    'print("rain clutter", W.CLUTTER_PER_MMH, W.CLUTTER_RMAX, "| fog gamma", W.FOG_GAMMA, "beta*V", W.FOG_BETA_V); '
    'Rp, I = W.fog_profile(3 / 50); print("đỉnh sương ở", round(float(Rp[I.argmax()]), 2), "m (kỳ vọng ~4.6)")'],
    capture_output=True, text=True)
print(chk.stdout, chk.stderr[-2000:])
assert 'fog gamma' in chk.stdout, 'weather.py không phải bản đã sửa sương'
import torch; print('torch', torch.__version__, '| cuda', torch.cuda.is_available())
assert torch.cuda.is_available(), 'Chưa bật GPU: Settings → Accelerator → GPU'
""")

md("## 2. Lấy dữ liệu: metadata trainval + keyframe LIDAR_TOP của scene Boston trong blob 01–06 (đọc luồng)")
code(r'''
%%writefile /kaggle/tmp/stream_extract.py
"""curl -sL URL | python3 stream_extract.py wanted.txt dst — chỉ giải nén file có tên trong danh sách."""
import os, sys, tarfile, time
wanted = set(l.strip() for l in open(sys.argv[1]) if l.strip())
dst = sys.argv[2]
n_seen = n_got = 0
t0 = time.time()
with tarfile.open(fileobj=sys.stdin.buffer, mode="r|gz") as tar:
    for m in tar:
        n_seen += 1
        name = m.name[2:] if m.name.startswith("./") else m.name
        if not m.isfile() or name not in wanted:
            continue
        path = os.path.join(dst, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with tar.extractfile(m) as f, open(path, "wb") as g:
            g.write(f.read())
        n_got += 1
        if n_got % 1000 == 0:
            print(f"  đã lấy {n_got} file ({n_seen} file đã đọc, {time.time() - t0:.0f} s)", flush=True)
print(f"xong: lấy {n_got} file trong {n_seen} file của blob, {time.time() - t0:.0f} s")
''')
code(r"""
t0 = time.time()
if not os.path.exists(f'{DATA}/v1.0-trainval/scene.json'):
    subprocess.run(f'curl -sL --retry 3 "{META_URL}" | tar -xz -C {DATA}', shell=True, check=True)
sd = json.load(open(f'{DATA}/v1.0-trainval/sample_data.json'))
T = lambda n: json.load(open(f'{DATA}/v1.0-trainval/{n}.json'))
loc = {l['token']: l['location'] for l in T('log')}
sc_loc = {s['token']: loc[s['log_token']] for s in T('scene')}
smp = {s['token']: sc_loc[s['scene_token']] for s in T('sample')}
wanted = sorted(d['filename'] for d in sd if d['is_key_frame'] and '/LIDAR_TOP/' in d['filename'] and smp[d['sample_token']].startswith(LOC))
del sd, smp
open('/kaggle/tmp/wanted.txt', 'w').write('\n'.join(wanted) + '\n')
print(f'metadata xong ({time.time() - t0:.0f} s); {len(wanted)} keyframe LIDAR_TOP của scene {LOC} trong toàn trainval, lấy những file có trong blob {BLOBS}')
""")
code(r"""
t0 = time.time()
for b in BLOBS:
    for attempt in range(3):
        p = subprocess.run(f'set -o pipefail; curl -sL --retry 3 "{BLOB_URL.format(b)}" | python3 /kaggle/tmp/stream_extract.py /kaggle/tmp/wanted.txt {DATA}',
                           shell=True, executable='/bin/bash', capture_output=True, text=True)
        print(f'blob {b:02d} lần {attempt + 1}: mã {p.returncode} |', p.stdout.strip().splitlines()[-1] if p.stdout.strip() else '', p.stderr[-300:], flush=True)
        if p.returncode == 0:
            break
    print(f'  đã có {len(glob.glob(f"{DATA}/samples/LIDAR_TOP/*.bin"))} keyframe, {time.time() - t0:.0f} s', flush=True)
n = len(glob.glob(f'{DATA}/samples/LIDAR_TOP/*.bin'))
print(f'{n} keyframe trên đĩa, {time.time() - t0:.0f} s')
subprocess.run('df -h /kaggle/tmp | tail -1', shell=True)
assert n > 6000, 'thiếu dữ liệu, chạy lại ô này'
""")

md("## 3. Đổi sang dataset.json của repo, rồi đóng gói thí nghiệm thời tiết (`trainexp.py weather`)")
code(r"""
t0 = time.time()
os.makedirs(f'{CODE}/data', exist_ok=True)
# trainexp.py weather đọc --tv; giữ tên file cũ cho gọn
p = subprocess.run([sys.executable, '-I', f'{CODE}/adapters.py', 'nusc', '--root', DATA, '--version', 'v1.0-trainval',
                    '--out', f'{CODE}/data/nusc_tv06.json'], capture_output=True, text=True)
print(p.stdout[-1500:], p.stderr[-3000:], f'{time.time() - t0:.0f} s')
assert p.returncode == 0
ds = json.load(open(f'{CODE}/data/nusc_tv06.json'))
from collections import Counter
print('địa điểm:', Counter(f['location'] for f in ds['frames'].values()), '| scene:', len({f['group'] for f in ds['frames'].values()}),
      '| scene mưa:', len({f['group'] for f in ds['frames'].values() if 'rain' in f['desc'].lower()}))
del ds
""")
code(r"""
t0 = time.time()
p = subprocess.run([sys.executable, '-I', f'{CODE}/trainexp.py', 'weather', '--tv', f'{CODE}/data/nusc_tv06.json',
                    '--out', PACK, '--procs', str(PROCS)], capture_output=True, text=True)
print(p.stdout[-5000:], p.stderr[-3000:], f'{time.time() - t0:.0f} s')
assert p.returncode == 0
subprocess.run(f'rm -rf {DATA}/samples; df -h /kaggle/tmp | tail -1', shell=True)  # gói đã có điểm, bỏ file gốc cho nhẹ đĩa
split = json.load(open(f'{PACK}/split.json'))
print({k: len(v) if isinstance(v, list) else v for k, v in split.items()})
p = subprocess.run([sys.executable, f'{CODE}/pillarnet.py', 'check', '--pack', PACK], capture_output=True, text=True)
print('pillarnet check:', p.stdout[-1500:], p.stderr[-1500:])
""")

md("## 4. Train 3 seed × 2 nhánh (A rồi W cho từng seed, để lỡ hết giờ vẫn có cặp so sánh được)")
code(r"""
def run(arm, seed):
    out = f'{RUNS}/{arm}_s{seed}'
    if os.path.exists(f'{out}/res.json'):
        print(out, 'đã có, bỏ qua'); return
    t0 = time.time()
    cmd = [sys.executable, f'{CODE}/pillarnet.py', 'train', '--pack', PACK, '--arm', arm, '--seed', str(seed),
           '--steps', str(STEPS), '--workers', str(min(4, PROCS)), '--out', out]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as pr:
        for line in pr.stdout:
            if line.startswith('step') and int(line.split()[1].split('/')[0]) % 2000:
                continue
            print(f'[{arm} s{seed}]', line.rstrip(), flush=True)
    assert pr.returncode == 0, f'{arm} s{seed} lỗi'
    print(f'--> {arm} s{seed} xong sau {(time.time() - t0) / 60:.1f} phút', flush=True)

import shutil
prev = sorted(glob.glob('/kaggle/input/**/runs_wx/*/res.json', recursive=True))
print('res.json từ lượt 2:', prev)
for f in prev:
    d = f'{RUNS}/{os.path.basename(os.path.dirname(f))}'
    os.makedirs(d, exist_ok=True)
    shutil.copy(f, f'{d}/res.json')
    if os.path.exists(os.path.join(os.path.dirname(f), 'log.txt')):
        shutil.copy(os.path.join(os.path.dirname(f), 'log.txt'), f'{d}/log.txt')
assert len(prev) >= 4, 'chưa thêm output của lượt 2 làm Input (Add Input → Your Work → notebookb1a4ccbd4f)'

T0 = time.time()
for seed in SEEDS:
    for arm in ARMS:
        run(arm, seed)
print(f'tổng thời gian train {(time.time() - T0) / 3600:.2f} giờ')
""")

md("## 5. Kết quả: bảng của repo + so W − A theo từng seed")
code(r"""
p = subprocess.run([sys.executable, f'{CODE}/pillarnet.py', 'report', RUNS], capture_output=True, text=True)
print(p.stdout, p.stderr[-1500:])
""")
code(r"""
import numpy as np, pandas as pd
CLS = ['car', 'truck', 'pedestrian', 'cyclist']
SETS = ['test_real', 'test_rain_real', 'test_rain_syn', 'test_fog_syn']
runs = {(r['arm'], r['seed']): r for r in (json.load(open(f)) for f in glob.glob(f'{RUNS}/*/res.json'))}
rows = []
for s in SETS:
    for c in CLS + ['mAP3', 'mAP4']:
        for seed in SEEDS:
            v = {}
            for arm in ARMS:
                r = runs.get((arm, seed))
                if r is None or s not in r:
                    continue
                if c in ('mAP3', 'mAP4'):
                    aps = [r[s][k]['ap'] for k in (CLS[:3] if c == 'mAP3' else CLS) if r[s][k]['ap'] is not None]
                    v[arm] = float(np.mean(aps)) if aps else None
                else:
                    v[arm] = r[s][c]['ap']
            if v.get('A') is not None and v.get('W') is not None:
                rows.append(dict(set=s, cls=c, seed=seed, A=v['A'], W=v['W'], diff=v['W'] - v['A']))
df = pd.DataFrame(rows)
df.to_csv(f'{RUNS}/summary_wx_per_seed.csv', index=False)
g = df.groupby(['set', 'cls'], sort=False).agg(A=('A', 'mean'), W=('W', 'mean'), diff=('diff', 'mean'),
                                              n_seed=('diff', 'size'), seed_W_hon=('diff', lambda x: int((x > 0).sum())))
def verdict(r):
    if r.n_seed < 3: return 'chưa đủ 3 seed'
    if r.seed_W_hon == 3: return 'W tốt hơn (cả 3 seed)'
    if r.seed_W_hon == 0: return 'W kém hơn (cả 3 seed)'
    return 'không kết luận'
g['ket_luan'] = g.apply(verdict, axis=1)
g = g.reset_index()
g.to_csv(f'{RUNS}/summary_wx.csv', index=False)
pd.set_option('display.width', 200)
print(g.round(3).to_string(index=False))
print('\nmAP3 (xe, xe tải, người) mưa thật →', g[(g.set == 'test_rain_real') & (g.cls == 'mAP3')].ket_luan.tolist())
print('Câu hỏi chính: test_rain_real / mAP4 →', g[(g.set == 'test_rain_real') & (g.cls == 'mAP4')].ket_luan.tolist())
print('Không được tụt: test_real / mAP4 →', g[(g.set == 'test_real') & (g.cls == 'mAP4')].ket_luan.tolist())
""")
code(r"""
subprocess.run(f'cd /kaggle/working && cp {PACK}/split.json runs_wx/ && zip -qr runs_wx_results.zip runs_wx -x "*/model.pt"', shell=True)
print(sorted(os.listdir(RUNS)))
""")

nb = {"cells": cells, "metadata": {"kaggle": {"accelerator": "nvidiaTeslaT4", "isInternetEnabled": True},
      "kernelspec": {"display_name": "Python 3", "name": "python3"}, "language_info": {"name": "python"}},
      "nbformat": 4, "nbformat_minor": 0}
for c in nb["cells"]:
    lines = c["source"].split("\n")
    c["source"] = [l + "\n" for l in lines[:-1]] + [lines[-1]]
json.dump(nb, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

# tự kiểm: mọi ô code (bỏ dòng magic) phải biên dịch được
import ast
bad = 0
for i, c in enumerate(cells):
    if c["cell_type"] != "code":
        continue
    s = "".join(c["source"]) if isinstance(c["source"], list) else c["source"]
    if s.startswith("%%writefile"):
        s = s.split("\n", 1)[1]
    try:
        ast.parse(s)
    except SyntaxError as e:
        bad += 1
        print("Ô", i, "lỗi cú pháp:", e)
print("written", len(cells), "cells ->", OUT, "| branch", BRANCH, HEAD, "| syntax errors:", bad)
sys.exit(1 if bad else 0)
