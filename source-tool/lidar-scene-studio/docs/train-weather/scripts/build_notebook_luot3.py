"""Dựng notebook Kaggle lượt 3 (N3-08C): nhánh đối chứng N (nhiễu thường cùng ngân sách) + phân tích theo khoảng cách
và cường độ. Chỉ cần python3 (stdlib).

python3 build_train_v4.py <thư mục source-tool/lidar-scene-studio> <thư mục chứa ctl.py, ana.py> <file .ipynb ra>
"""
import json, os, subprocess, sys

SRC, EXTRA, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
FILES = ["core.py", "nd.py", "maps.py", "mesh.py", "insert.py", "weather.py", "adapters.py", "trainexp.py", "pillarnet.py"]
try:
    HEAD = subprocess.run(["git", "-C", SRC, "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
except Exception:
    HEAD = ""
HEAD = HEAD or "f3609eb"
BRANCH = "khai/rain-clutter-calib"

cells = []
def md(s): cells.append({"cell_type": "markdown", "metadata": {}, "source": s.strip("\n")})
def code(s): cells.append({"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [], "source": s.strip("\n")})

md(r"""
# N3-08C · Lượt 3: nhánh đối chứng "nhiễu thường" + phân tích theo khoảng cách và cường độ

Code nhánh `""" + BRANCH + "` @ `" + HEAD + r"""` (mưa hiệu chỉnh, sương theo LiDAR_fog_sim), cùng dữ liệu và cách chia như lượt 2 (blob 01–06, scene Boston: 160 scene train khô, 54 scene test khô, 93 scene mưa thật).

**Lượt 2 đã cho thấy:** W (thêm mưa/sương mô phỏng) hơn A (chỉ khô) trên mưa thật, mAP4 0,475 → 0,489, cả 3 seed, cả 4 lớp, và không tụt khi khô.

**Câu hỏi lượt 3:** cái giúp có phải là **mô hình vật lý** của tool, hay chỉ là "thêm nhiễu nào cũng được"?
- **N (đối chứng):** với mỗi frame, chạy đúng mô phỏng mà W nhận (cùng mô hình, cùng mức, cùng rng), đếm số điểm mất và số điểm giả thêm gần cảm biến trong vùng detector thấy, rồi áp lên frame gốc **cùng số lượng** nhưng không có vật lý: bỏ điểm ngẫu nhiên đều (không theo khoảng cách, độ phản xạ, mặt đường ướt), thêm điểm giả rải đều 1,5–40 m, rung 2 cm. 50% frame được thay, 20000 bước, seed 1–3, y như W.
- A, W: dùng lại model và `res.json` của lượt 2 (không train lại).
- **Tiêu chí:** W tốt hơn N về mưa thật ở cả 3 seed thì kết luận được là mô hình vật lý giúp.

**Phân tích thêm (chấm lại 9 model A/N/W × 3 seed):**
- AP theo khoảng cách 0–20 / 20–30 / 30–40 m trên test_real, test_rain_real, test_rain_syn, test_fog_syn.
- mAP4 theo cường độ: mưa 0 / 10 / 25 / 50 mm/h, sương tầm nhìn ∞ / 150 / 100 / 50 / 30 m (sinh thêm từ test_real).

**Trước khi chạy:** Add Input → Your Work → **notebookb1a4ccbd4f** (model A/W seed 1, 2) **và n3-08c-train-wx-v2b-kaggle** (model A/W seed 3 + res.json đủ 6 lượt). Accelerator **GPU T4 x2**, Internet **on**, rồi **Save Version → Save & Run All**.
Thời gian ước tính: khoảng 1,5 giờ dữ liệu, 3 lượt N chạy song song trên 2 GPU (khoảng 2 giờ), chấm lại khoảng 40 phút: tổng khoảng 4–4,5 giờ.
Kết quả: `/kaggle/working/runs_ctl/` (`summary_ctl.csv`, `range.csv`, `levels.csv`, `levels.png`, `res.json` từng lượt) và file zip.
""")

code(r"""
import os, sys, json, time, subprocess, glob, shutil
META_URL = 'https://d36yt3mvayqw5m.cloudfront.net/public/v1.0/v1.0-trainval_meta.tgz'
BLOB_URL = 'https://d36yt3mvayqw5m.cloudfront.net/public/v1.0/v1.0-trainval{:02d}_blobs.tgz'
BLOBS = [1, 2, 3, 4, 5, 6]
LOC = 'boston'
CODE = '/kaggle/tmp/lss'            # code của repo
DATA = '/kaggle/tmp/nuscenes'
PACK = '/kaggle/tmp/pack_wx'        # gói của trainexp.py weather (không cần train_ins: W đã train ở lượt 2)
PACK_N = '/kaggle/tmp/pack_n'       # như PACK nhưng train_ins → train_noise (nhánh N)
PACK_LV = '/kaggle/tmp/pack_lv'     # tập thử theo cường độ
RUNS = '/kaggle/working/runs_ctl'
ANA = f'{RUNS}/ana'
STEPS = 20000
SEEDS = [1, 2, 3]
PROCS = max(2, os.cpu_count() or 2)
for d in (CODE, DATA, RUNS, ANA):
    os.makedirs(d, exist_ok=True)
print('CPU:', os.cpu_count(), '| python', sys.version.split()[0])
subprocess.run('nvidia-smi --query-gpu=name,memory.total --format=csv', shell=True)
""")

md("## 1. Code của repo (nhánh `" + BRANCH + "` @ `" + HEAD + "`) + 2 script của lượt 3 (không sửa code repo)")
for f in FILES:
    src = open(os.path.join(SRC, f), encoding="utf-8").read()
    code("%%writefile /kaggle/tmp/lss/" + f + "\n" + src)
for f in ("ctl.py", "ana.py"):
    src = open(os.path.join(EXTRA, f), encoding="utf-8").read()
    code("%%writefile /kaggle/tmp/" + f + "\n" + src)

code(r"""
# Hai chỗ vá trong notebook (không đổi code repo):
# 1) lỗi chỉ số ô ở mép lưới (lượt 2): kẹp về H - 1
# 2) cho phép nhãn nhánh "N" (đọc train_ins như W; ở PACK_N, train_ins trỏ sang train_noise)
src = open(f'{CODE}/pillarnet.py', encoding='utf-8').read()
for old, new in [('        i, j = int(cx), int(cy)\n', '        i, j = min(int(cx), H - 1), min(int(cy), H - 1)  # numpy 2: (x + R) / 0,4 ở float32 có thể làm tròn thành H\n'),
                 ('choices=["A", "C", "W"]', 'choices=["A", "C", "W", "N"]')]:
    assert src.count(old) == 1, old
    src = src.replace(old, new)
open(f'{CODE}/pillarnet.py', 'w', encoding='utf-8').write(src)
print('đã vá pillarnet.py')

# Model và kết quả của lượt 2 (A/W × 3 seed)
MODELS, RESS = {}, {}
for f in sorted(glob.glob('/kaggle/input/**/runs_wx/*/model.pt', recursive=True)):
    MODELS[os.path.basename(os.path.dirname(f))] = f
for f in sorted(glob.glob('/kaggle/input/**/runs_wx/*/res.json', recursive=True)):
    RESS[os.path.basename(os.path.dirname(f))] = f
need = [f'{a}_s{s}' for a in 'AW' for s in SEEDS]
print('model:', {k: MODELS.get(k) for k in need})
miss = [k for k in need if k not in MODELS or k not in RESS]
assert not miss, f'thiếu {miss}: Add Input → Your Work → notebookb1a4ccbd4f và n3-08c-train-wx-v2b-kaggle'
for k in need:
    os.makedirs(f'{RUNS}/{k}', exist_ok=True)
    shutil.copy(RESS[k], f'{RUNS}/{k}/res.json')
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


md("## 2. Lấy dữ liệu (như lượt 2): metadata trainval + keyframe LIDAR_TOP của scene Boston trong blob 01–06")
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

md("## 3. Đóng gói: tập thử như lượt 2, train_real, train_noise (nhánh N) và tập thử theo cường độ")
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
p = subprocess.run([sys.executable, '-I', f'{CODE}/trainexp.py', 'weather', '--tv', f'{CODE}/data/nusc_tv06.json', '--out', PACK,
                    '--procs', str(PROCS), '--only', 'train_real', 'test_real', 'test_rain_real', 'test_rain_syn', 'test_fog_syn'],
                   capture_output=True, text=True)
print(p.stdout[-5000:], p.stderr[-3000:], f'{time.time() - t0:.0f} s')
assert p.returncode == 0
split = json.load(open(f'{PACK}/split.json'))
print({k: len(v) if isinstance(v, list) else v for k, v in split.items()})
""")
code(r"""
# Nhánh N: train_noise (cùng frame, cùng mô hình/mức như train_ins của W, nhưng nhiễu không có vật lý). Cần file điểm gốc.
t0 = time.time()
p = subprocess.run([sys.executable, '/kaggle/tmp/ctl.py', 'noise', '--tv', f'{CODE}/data/nusc_tv06.json', '--pack', PACK,
                    '--procs', str(PROCS)], capture_output=True, text=True)
print(p.stdout[-3000:], p.stderr[-3000:], f'{time.time() - t0:.0f} s')
assert p.returncode == 0
# Tập thử theo cường độ (từ test_real, seed 2 như test_rain_syn / test_fog_syn)
t0 = time.time()
p = subprocess.run([sys.executable, '/kaggle/tmp/ctl.py', 'levels', '--tv', f'{CODE}/data/nusc_tv06.json', '--pack', PACK,
                    '--out', PACK_LV, '--procs', str(PROCS)], capture_output=True, text=True)
print(p.stdout[-3000:], p.stderr[-3000:], f'{time.time() - t0:.0f} s')
assert p.returncode == 0
subprocess.run(f'rm -rf {DATA}/samples; df -h /kaggle/tmp | tail -1', shell=True)
os.makedirs(PACK_N, exist_ok=True)
for d in ['train_real', 'test_real', 'test_rain_real', 'test_rain_syn', 'test_fog_syn']:
    if not os.path.exists(f'{PACK_N}/{d}'):
        os.symlink(f'{PACK}/{d}', f'{PACK_N}/{d}')
if not os.path.exists(f'{PACK_N}/train_ins'):
    os.symlink(f'{PACK}/train_noise', f'{PACK_N}/train_ins')
print(sorted(os.listdir(PACK_N)), sorted(os.listdir(PACK_LV)))
""")

md("## 4. Train N × 3 seed (2 GPU thì song song, 1 GPU thì lần lượt) và chấm lại 9 model theo khoảng cách / cường độ")
code(r"""
def start(name, cmd, gpu):
    log = f'/kaggle/tmp/{name}.log'
    env = dict(os.environ, CUDA_VISIBLE_DEVICES=str(gpu))
    return name, subprocess.Popen(cmd, stdout=open(log, 'w'), stderr=subprocess.STDOUT, env=env, text=True), log

def wait_all(jobs, every=120):
    last = {}
    while any(p.poll() is None for _, p, _ in jobs):
        time.sleep(every)
        for name, p, log in jobs:
            lines = [l for l in open(log).read().splitlines() if l.strip()]
            steps = [l for l in lines if l.startswith('step') and int(l.split()[1].split('/')[0]) % 2000 == 0]
            other = [l for l in lines if not l.startswith('step') and 'Warning' not in l and 'sched.step' not in l]
            msg = (steps[-1] if steps else '') + (' | ' + other[-1] if other else '')
            if msg and last.get(name) != msg:
                print(f'[{name}]', msg, flush=True)
                last[name] = msg
    for name, p, log in jobs:
        if p.returncode:
            print(f'[{name}] LỖI mã {p.returncode}\n', open(log).read()[-3000:], flush=True)
    assert all(p.returncode == 0 for _, p, _ in jobs)

def train_cmd(seed):
    return [sys.executable, f'{CODE}/pillarnet.py', 'train', '--pack', PACK_N, '--arm', 'N', '--seed', str(seed),
            '--steps', str(STEPS), '--workers', '2', '--out', f'{RUNS}/N_s{seed}']

SETS = [f'{PACK}/{s}' for s in ['test_real', 'test_rain_real', 'test_rain_syn', 'test_fog_syn']] + \
       [f'{PACK_LV}/{s}' for s in ['test_rain_10', 'test_rain_50', 'test_fog_150', 'test_fog_100', 'test_fog_30']]

def ana_cmd(names):
    # một tiến trình bash chấm lần lượt nhiều model; model nào đã có kết quả thì bỏ qua
    parts = []
    for k in names:
        if os.path.exists(f'{ANA}/{k}.json'):
            continue
        arm, seed = k.split('_s')
        mp = MODELS.get(k, f'{RUNS}/{k}/model.pt')
        parts.append(' '.join([sys.executable, '/kaggle/tmp/ana.py', '--model', f'"{mp}"', '--arm', arm, '--seed', seed,
                               '--sets', *SETS, '--out', f'{ANA}/{k}.json']))
    return ['bash', '-c', ' && '.join(parts) if parts else 'true']

import torch
NG = torch.cuda.device_count()
print('số GPU:', NG)
assert NG >= 1, 'Chưa bật GPU'
T0 = time.time()
todo = [s for s in SEEDS if not os.path.exists(f'{RUNS}/N_s{s}/res.json')]
if NG >= 2:
    # đợt 1: N s1 (GPU 0) song song N s2 (GPU 1)
    jobs = [start(f'N_s{s}', train_cmd(s), g) for s, g in zip(todo[:2], (0, 1))]
    wait_all(jobs)
    print(f'--> đợt 1 xong sau {(time.time() - T0) / 60:.0f} phút', flush=True)
    # đợt 2: N s3 (GPU 0) song song chấm lại 6 model A/W (GPU 1)
    jobs = [start(f'N_s{s}', train_cmd(s), 0) for s in todo[2:]]
    jobs.append(start('ana_AW', ana_cmd([f'{a}_s{s}' for a in 'AW' for s in SEEDS]), 1))
    wait_all(jobs)
    print(f'--> đợt 2 xong sau {(time.time() - T0) / 60:.0f} phút', flush=True)
    # đợt 3: chấm lại 3 model N
    jobs = [start('ana_N1', ana_cmd(['N_s1', 'N_s2']), 0), start('ana_N2', ana_cmd(['N_s3']), 1)]
    wait_all(jobs, every=60)
else:
    # 1 GPU (vd P100): chạy lần lượt, kết quả như bản 2 GPU, chỉ lâu hơn
    for s in todo:
        wait_all([start(f'N_s{s}', train_cmd(s), 0)])
        print(f'--> N s{s} xong sau {(time.time() - T0) / 60:.0f} phút', flush=True)
    wait_all([start('ana_all', ana_cmd([f'{a}_s{s}' for a in 'AWN' for s in SEEDS]), 0)], every=60)
print(f'tổng {(time.time() - T0) / 3600:.2f} giờ')
""")

md("## 5. Kết quả: W so với N (câu hỏi chính), N so với A, theo từng seed")
code(r"""
p = subprocess.run([sys.executable, f'{CODE}/pillarnet.py', 'report', RUNS], capture_output=True, text=True)
print(p.stdout, p.stderr[-1500:])
""")
code(r"""
import numpy as np, pandas as pd
pd.set_option('display.width', 220)
CLS = ['car', 'truck', 'pedestrian', 'cyclist']
MAIN = ['test_real', 'test_rain_real', 'test_rain_syn', 'test_fog_syn']
runs = {(r['arm'], r['seed']): r for r in (json.load(open(f)) for f in glob.glob(f'{RUNS}/*/res.json'))}

def val(sc, c):
    if c in ('mAP3', 'mAP4'):
        aps = [sc[k]['ap'] for k in (CLS[:3] if c == 'mAP3' else CLS) if sc[k]['ap'] is not None]
        return float(np.mean(aps)) if aps else None
    return sc[c]['ap']

def verdict(n, k):
    if n < 3: return 'chưa đủ 3 seed'
    return 'hơn (cả 3 seed)' if k == 3 else 'kém (cả 3 seed)' if k == 0 else 'không kết luận'

rows = []
for s in MAIN:
    for c in CLS + ['mAP3', 'mAP4']:
        for seed in SEEDS:
            v = {arm: val(runs[(arm, seed)][s], c) for arm in 'ANW' if (arm, seed) in runs}
            rows.append(dict(set=s, cls=c, seed=seed, **v))
df = pd.DataFrame(rows)
df.to_csv(f'{RUNS}/summary_ctl_per_seed.csv', index=False)
out = []
for (s, c), g in df.groupby(['set', 'cls'], sort=False):
    r = dict(set=s, cls=c, A=g.A.mean(), N=g.N.mean(), W=g.W.mean())
    for x, y in (('W', 'N'), ('N', 'A'), ('W', 'A')):
        d = (g[x] - g[y]).dropna()
        r[f'{x}-{y}'] = d.mean()
        r[f'{x}>{y} seed'] = int((d > 0).sum())
        r[f'{x} vs {y}'] = verdict(len(d), int((d > 0).sum()))
    out.append(r)
summ = pd.DataFrame(out)
summ.to_csv(f'{RUNS}/summary_ctl.csv', index=False)
print(summ.round(3).to_string(index=False))
q = summ[(summ.set == 'test_rain_real') & (summ.cls == 'mAP4')].iloc[0]
print(f"\nCâu hỏi chính, mưa thật mAP4: A {q.A:.3f} | N {q.N:.3f} | W {q.W:.3f} → W so với N: {q['W vs N']}, N so với A: {q['N vs A']}")
""")
code(r"""
# Theo khoảng cách và theo cường độ (chấm lại bằng ana.py)
ana = [json.load(open(f)) for f in sorted(glob.glob(f'{ANA}/*.json'))]
print(len(ana), 'model đã chấm lại:', sorted(f"{r['arm']}_s{r['seed']}" for r in ana))
rows = []
for r in ana:
    for s, d in r.items():
        if not isinstance(d, dict):
            continue
        for b, sc in d.items():
            rows.append(dict(arm=r['arm'], seed=r['seed'], set=s, bin=b, mAP4=val(sc, 'mAP4'),
                             **{c: sc[c]['ap'] for c in CLS}, n_car=sc['car']['n'], n_ped=sc['pedestrian']['n']))
ad = pd.DataFrame(rows)
ad.to_csv(f'{RUNS}/ana_per_seed.csv', index=False)

def table(sub, keys):
    t = sub.pivot_table(index=keys + ['seed'], columns='arm', values='mAP4').reset_index()
    g = t.groupby(keys, sort=False)
    res = g[['A', 'N', 'W']].mean()
    res['W-A'] = g.apply(lambda x: (x.W - x.A).mean())
    res['W>A seed'] = g.apply(lambda x: int((x.W > x.A).sum()))
    res['W-N'] = g.apply(lambda x: (x.W - x.N).mean())
    res['W>N seed'] = g.apply(lambda x: int((x.W > x.N).sum()))
    return res.reset_index()

rng_t = table(ad[ad.bin != 'all'], ['set', 'bin'])
rng_t.to_csv(f'{RUNS}/range.csv', index=False)
print('mAP4 theo khoảng cách\n', rng_t.round(3).to_string(index=False))

LV = [('test_real', 'mưa', 0), ('test_rain_10', 'mưa', 10), ('test_rain_syn', 'mưa', 25), ('test_rain_50', 'mưa', 50),
      ('test_real', 'sương', 0), ('test_fog_150', 'sương', 1 / 150), ('test_fog_100', 'sương', 1 / 100),
      ('test_fog_syn', 'sương', 1 / 50), ('test_fog_30', 'sương', 1 / 30)]
lv = []
for s, kind, x in LV:
    sub = ad[(ad.set == s) & (ad.bin == 'all')]
    if len(sub):
        lv.append(table(sub, ['set']).assign(kind=kind, x=x))
lv = pd.concat(lv)
lv.to_csv(f'{RUNS}/levels.csv', index=False)
print('\nmAP4 theo cường độ\n', lv.round(3).to_string(index=False))

import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
fig, axs = plt.subplots(1, 2, figsize=(11, 4))
for ax, kind, xl in zip(axs, ['mưa', 'sương'], ['mưa (mm/h)', 'tầm nhìn sương (m)']):
    t = lv[lv.kind == kind].sort_values('x')
    for arm, col in zip('ANW', ['#888888', '#d08c2b', '#2b6cd0']):
        ax.plot(t.x, t[arm], 'o-', color=col, label={'A': 'A: chỉ khô', 'N': 'N: nhiễu thường', 'W': 'W: mưa/sương mô phỏng'}[arm])
    if kind == 'sương':
        ax.set_xticks(t.x); ax.set_xticklabels(['∞' if v == 0 else f'{1 / v:.0f}' for v in t.x])
    ax.set_xlabel(xl); ax.set_ylabel('mAP4 (trung bình 3 seed)'); ax.grid(alpha=.3); ax.legend()
plt.tight_layout(); plt.savefig(f'{RUNS}/levels.png', dpi=130)
print('đã lưu levels.png')
""")
code(r"""
subprocess.run(f'cd /kaggle/working && cp {PACK}/split.json runs_ctl/ && zip -qr runs_ctl_results.zip runs_ctl -x "*/model.pt"', shell=True)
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
