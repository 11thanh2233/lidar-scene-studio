"""N3-08C lượt 3 chạy trên máy có GPU (bản chuyển từ notebook Kaggle N3-08C_train_wx_v3b_KAGGLE).

Việc làm: train nhánh đối chứng N (nhiễu thường cùng ngân sách) × 3 seed, rồi chấm lại 9 model (A, W của lượt 2 + N)
theo khoảng cách và cường độ thời tiết. A và W KHÔNG train lại: lấy model.pt của lượt 2 (thư mục --prev).

  python run_local.py --prev models_luot2 --work work_n308c --nusc /data/nuscenes          # đã có nuScenes trainval
  python run_local.py --prev models_luot2 --work work_n308c --download                      # chưa có: tải blob 01–06

Chạy lại cùng lệnh sau khi bị ngắt: bước nào đã xong thì bỏ qua.
Kết quả: <work>/runs_ctl/ (summary_ctl.csv, range.csv, levels.csv, levels.png, ana/*.json, N_s*/res.json, log.txt).
"""
import argparse, glob, json, os, shutil, subprocess, sys, tarfile, time, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
META_URL = "https://d36yt3mvayqw5m.cloudfront.net/public/v1.0/v1.0-trainval_meta.tgz"
BLOB_URL = "https://d36yt3mvayqw5m.cloudfront.net/public/v1.0/v1.0-trainval{:02d}_blobs.tgz"
BLOBS = [1, 2, 3, 4, 5, 6]
SEEDS = [1, 2, 3]
MAIN = ["test_real", "test_rain_real", "test_rain_syn", "test_fog_syn"]
LEVELS = ["test_rain_10", "test_rain_50", "test_fog_150", "test_fog_100", "test_fog_30"]
EXPECT = {"train": 160, "test": 54, "rain_real": 93}

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("--prev", type=Path, required=True, help="thư mục có A_s1..A_s3, W_s1..W_s3 (mỗi thư mục có model.pt) và split.json")
ap.add_argument("--work", type=Path, required=True, help="thư mục làm việc (cần khoảng 60 GB trống)")
ap.add_argument("--nusc", type=Path, help="thư mục nuScenes đã có (chứa v1.0-trainval/ và samples/)")
ap.add_argument("--download", action="store_true", help="tải metadata + keyframe LIDAR_TOP Boston của blob 01–06 vào <work>/nuscenes")
ap.add_argument("--gpus", default=None, help="vd 0 hoặc 0,1; mặc định: mọi GPU thấy được")
ap.add_argument("--procs", type=int, default=max(2, min(8, os.cpu_count() or 2)), help="số tiến trình đóng gói dữ liệu")
ap.add_argument("--workers", type=int, default=4, help="DataLoader workers mỗi lượt train")
ap.add_argument("--steps", type=int, default=20000)
a = ap.parse_args()
assert a.nusc or a.download, "cần --nusc <thư mục nuScenes> hoặc --download"

W = a.work.resolve()
LSS, PACK, PACK_N, PACK_LV, RUNS = W / "lss", W / "pack_wx", W / "pack_n", W / "pack_lv", W / "runs_ctl"
ANA = RUNS / "ana"
for d in (W, LSS, RUNS, ANA):
    d.mkdir(parents=True, exist_ok=True)
LOG = open(RUNS / "log.txt", "a", encoding="utf-8")
ENV = dict(os.environ, LSS_DIR=str(LSS), PYTHONIOENCODING="utf-8")


def say(*x):
    s = " ".join(str(v) for v in x)
    print(s, flush=True)
    LOG.write(time.strftime("%H:%M:%S ") + s + "\n")
    LOG.flush()


def run(cmd, **kw):
    say("$", " ".join(str(c) for c in cmd))
    p = subprocess.run([str(c) for c in cmd], env=ENV, capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)
    say(p.stdout[-4000:], p.stderr[-3000:])
    assert p.returncode == 0, f"lỗi: {cmd}"
    return p


# ---------------------------------------------------------------- 0. kiểm tra đầu vào
import torch
GPUS = [int(g) for g in a.gpus.split(",")] if a.gpus else list(range(torch.cuda.device_count()))
assert GPUS, "không thấy GPU (torch.cuda.is_available() = False)"
say("torch", torch.__version__, "| GPU:", GPUS, [torch.cuda.get_device_name(g) for g in GPUS] if torch.cuda.is_available() else "(không thấy CUDA)")
MODELS = {}
for arm in "AW":
    for s in SEEDS:
        k = f"{arm}_s{s}"
        m = a.prev / k / "model.pt"
        assert m.exists(), f"thiếu {m}: xem README, mục 'File cần có'"
        MODELS[k] = m.resolve()
SPLIT_PREV = json.load(open(a.prev / "split.json"))
say("model lượt 2:", {k: str(v) for k, v in MODELS.items()})

# ---------------------------------------------------------------- 1. code repo (bản f3609eb) + 2 chỗ vá như notebook
for f in (HERE / "lss").glob("*.py"):
    shutil.copy(f, LSS / f.name)
for f in ("ctl.py", "ana.py"):
    shutil.copy(HERE / f, W / f)
src = (LSS / "pillarnet.py").read_text(encoding="utf-8")
for old, new in [("        i, j = int(cx), int(cy)\n", "        i, j = min(int(cx), H - 1), min(int(cy), H - 1)\n"),
                 ('choices=["A", "C", "W"]', 'choices=["A", "C", "W", "N"]')]:
    if old in src:
        src = src.replace(old, new)
assert 'choices=["A", "C", "W", "N"]' in src and "min(int(cx), H - 1)" in src
(LSS / "pillarnet.py").write_text(src, encoding="utf-8")

# ---------------------------------------------------------------- 2. dữ liệu
DATA = a.nusc.resolve() if a.nusc else W / "nuscenes"


def stream_extract(url, wanted, dst):
    n_got = 0
    with urllib.request.urlopen(url) as r, tarfile.open(fileobj=r, mode="r|gz") as tar:
        for m in tar:
            name = m.name[2:] if m.name.startswith("./") else m.name
            if wanted is not None and (not m.isfile() or name not in wanted):
                continue
            if wanted is None:
                tar.extract(m, dst)
                continue
            p = dst / name
            p.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(m) as f, open(p, "wb") as g:
                g.write(f.read())
            n_got += 1
    return n_got


if a.download and not (DATA / "done_blobs.txt").exists():
    DATA.mkdir(parents=True, exist_ok=True)
    if not (DATA / "v1.0-trainval" / "scene.json").exists():
        say("tải metadata trainval ...")
        stream_extract(META_URL, None, DATA)
    T = lambda n: json.load(open(DATA / "v1.0-trainval" / f"{n}.json"))
    loc = {l["token"]: l["location"] for l in T("log")}
    sc_loc = {s["token"]: loc[s["log_token"]] for s in T("scene")}
    smp = {s["token"]: sc_loc[s["scene_token"]] for s in T("sample")}
    wanted = {d["filename"] for d in T("sample_data") if d["is_key_frame"] and "/LIDAR_TOP/" in d["filename"]
              and smp[d["sample_token"]].startswith("boston")}
    done = set((DATA / "done_blobs.part").read_text().split()) if (DATA / "done_blobs.part").exists() else set()
    for b in BLOBS:
        if str(b) in done:
            continue
        t0 = time.time()
        for attempt in range(3):
            try:
                n = stream_extract(BLOB_URL.format(b), wanted, DATA)
                break
            except Exception as e:  # mạng rớt: thử lại cả blob
                say(f"blob {b:02d} lỗi lần {attempt + 1}: {e}")
        else:
            raise SystemExit(f"không tải được blob {b:02d}")
        done.add(str(b))
        (DATA / "done_blobs.part").write_text(" ".join(sorted(done)))
        say(f"blob {b:02d}: {n} file, {time.time() - t0:.0f} s")
    (DATA / "done_blobs.txt").write_text("ok")

DS = LSS / "data" / "nusc_tv06.json"
if not DS.exists():
    (LSS / "data").mkdir(exist_ok=True)
    run([sys.executable, "-I", LSS / "adapters.py", "nusc", "--root", DATA, "--version", "v1.0-trainval", "--out", W / "nusc_all.json"])
    ds = json.load(open(W / "nusc_all.json"))
    keep = set(SPLIT_PREV["train"]) | set(SPLIT_PREV["test"]) | set(SPLIT_PREV["rain_real"])
    ds["frames"] = {k: f for k, f in ds["frames"].items() if f["group"] in keep and f["location"].startswith("boston")}
    have = {f["group"] for f in ds["frames"].values()}
    assert have == keep, f"thiếu {len(keep - have)} scene của lượt 2 trong dữ liệu (vd {sorted(keep - have)[:5]})"
    json.dump(ds, open(DS, "w"))
    say(f"dataset: {len(ds['frames'])} frame, {len(have)} scene (lượt 2 trên Kaggle: 12318 frame, 307 scene)")
    del ds

# ---------------------------------------------------------------- 3. đóng gói
if not (PACK / "test_fog_syn" / "meta.json").exists():
    run([sys.executable, "-I", LSS / "trainexp.py", "weather", "--tv", DS, "--out", PACK, "--procs", a.procs,
         "--only", "train_real", *MAIN])
split = json.load(open(PACK / "split.json"))
for k in ("train", "test", "rain_real"):
    assert sorted(split[k]) == sorted(SPLIT_PREV[k]), f"cách chia {k} khác lượt 2: dừng để không lẫn scene train vào test"
say("cách chia khớp lượt 2:", {k: len(split[k]) for k in EXPECT})
if not (PACK / "train_noise" / "meta.json").exists():
    run([sys.executable, W / "ctl.py", "noise", "--tv", DS, "--pack", PACK, "--procs", a.procs])
if not (PACK_LV / LEVELS[-1] / "meta.json").exists():
    run([sys.executable, W / "ctl.py", "levels", "--tv", DS, "--pack", PACK, "--out", PACK_LV, "--procs", a.procs])
PACK_N.mkdir(exist_ok=True)
for d in ["train_real"] + MAIN:
    if not (PACK_N / d).exists():
        shutil.copytree(PACK / d, PACK_N / d) if os.name == "nt" else os.symlink(PACK / d, PACK_N / d)
if not (PACK_N / "train_ins").exists():
    shutil.copytree(PACK / "train_noise", PACK_N / "train_ins") if os.name == "nt" else os.symlink(PACK / "train_noise", PACK_N / "train_ins")

# ---------------------------------------------------------------- 4. train N, chấm lại 9 model
SETS = [PACK / s for s in MAIN] + [PACK_LV / s for s in LEVELS]


def job_train(s):
    return [sys.executable, LSS / "pillarnet.py", "train", "--pack", PACK_N, "--arm", "N", "--seed", s, "--steps", a.steps,
            "--workers", a.workers, "--out", RUNS / f"N_s{s}"]


def job_ana(k):
    arm, s = k.split("_s")
    m = MODELS.get(k, RUNS / k / "model.pt")
    return [sys.executable, W / "ana.py", "--model", m, "--arm", arm, "--seed", s, "--sets", *SETS, "--out", ANA / f"{k}.json"]


queue = [(f"N_s{s}", job_train(s)) for s in SEEDS if not (RUNS / f"N_s{s}" / "res.json").exists()]
queue += [(k, job_ana(k)) for k in [f"{x}_s{s}" for x in "AW" for s in SEEDS] if not (ANA / f"{k}.json").exists()]
later = [(k, job_ana(k)) for k in [f"N_s{s}" for s in SEEDS] if not (ANA / f"{k}.json").exists()]
say(f"việc: {len(queue) + len(later)} | chạy song song trên {len(GPUS)} GPU")
T0, running = time.time(), {}
while queue or later or running:
    if not queue and later and all((RUNS / f"N_s{s}" / "res.json").exists() for s in SEEDS):
        queue, later = later, []      # chấm model N khi cả 3 lượt train đã xong
    free = [g for g in GPUS if g not in running.values()]
    while queue and free:
        k, cmd = queue.pop(0)
        g = free.pop(0)
        logf = open(RUNS / f"{k}.{'train' if cmd[1] == LSS / 'pillarnet.py' else 'ana'}.log", "w", encoding="utf-8")
        p = subprocess.Popen([str(c) for c in cmd], stdout=logf, stderr=subprocess.STDOUT,
                             env=dict(ENV, CUDA_VISIBLE_DEVICES=str(g)))
        running[(k, p, logf.name)] = g
        say(f"bắt đầu {k} trên GPU {g}")
    time.sleep(int(os.environ.get('POLL_S', 60)))
    for key in list(running):
        k, p, lf = key
        if p.poll() is None:
            continue
        g = running.pop(key)
        tail = open(lf, encoding="utf-8", errors="replace").read()[-2000:]
        assert p.returncode == 0, f"{k} lỗi (mã {p.returncode}), xem {lf}:\n{tail}"
        say(f"xong {k} (GPU {g}) sau {(time.time() - T0) / 60:.0f} phút")

# ---------------------------------------------------------------- 5. tổng hợp (mọi con số từ ana/*.json: 9 model, cùng tập thử)
import numpy as np
import pandas as pd
CLS = ["car", "truck", "pedestrian", "cyclist"]


def val(sc, c):
    if c in ("mAP3", "mAP4"):
        aps = [sc[k]["ap"] for k in (CLS[:3] if c == "mAP3" else CLS) if sc[k]["ap"] is not None]
        return float(np.mean(aps)) if aps else None
    return sc[c]["ap"]


rows = []
for f in sorted(ANA.glob("*.json")):
    r = json.load(open(f))
    for s, d in r.items():
        if isinstance(d, dict):
            for b, sc in d.items():
                rows.append(dict(arm=r["arm"], seed=r["seed"], set=s, bin=b, **{c: val(sc, c) for c in CLS + ["mAP3", "mAP4"]}))
ad = pd.DataFrame(rows)
ad.to_csv(RUNS / "ana_per_seed.csv", index=False)


def table(sub, keys, metric):
    t = sub.pivot_table(index=keys + ["seed"], columns="arm", values=metric).reset_index()
    out = []
    for kv, g in t.groupby(keys, sort=False):
        r = dict(zip(keys, kv if isinstance(kv, tuple) else (kv,)), A=g.A.mean(), N=g.N.mean(), W=g.W.mean())
        for x, y in (("W", "N"), ("N", "A"), ("W", "A")):
            d = (g[x] - g[y]).dropna()
            k, kneg = int((d > 0).sum()), int((d < 0).sum())
            r[f"{x}-{y}"], r[f"{x}>{y} seed"] = d.mean(), k
            r[f"{x} vs {y}"] = "chưa đủ 3 seed" if len(d) < 3 else "hơn (cả 3 seed)" if k == 3 else "kém (cả 3 seed)" if kneg == 3 else "không kết luận"
        out.append(r)
    return pd.DataFrame(out)


pd.set_option("display.width", 250)
allb = ad[ad.bin == "all"]
summ = pd.concat([table(allb[allb.set.isin(MAIN)], ["set"], c).assign(cls=c) for c in CLS + ["mAP3", "mAP4"]])
summ.to_csv(RUNS / "summary_ctl.csv", index=False)
say(summ.round(3).to_string(index=False))
q = summ[(summ.set == "test_rain_real") & (summ.cls == "mAP4")].iloc[0]
say(f"\nCÂU HỎI CHÍNH, mưa thật mAP4: A {q.A:.3f} | N {q.N:.3f} | W {q.W:.3f} → W so với N: {q['W vs N']} | N so với A: {q['N vs A']}")
rng_t = table(ad[ad.bin != "all"], ["set", "bin"], "mAP4")
rng_t.to_csv(RUNS / "range.csv", index=False)
say("\nmAP4 theo khoảng cách\n" + rng_t.round(3).to_string(index=False))
LV = [("test_real", "mưa", 0), ("test_rain_10", "mưa", 10), ("test_rain_syn", "mưa", 25), ("test_rain_50", "mưa", 50),
      ("test_real", "sương", 0), ("test_fog_150", "sương", 1 / 150), ("test_fog_100", "sương", 1 / 100),
      ("test_fog_syn", "sương", 1 / 50), ("test_fog_30", "sương", 1 / 30)]
lv = pd.concat([table(allb[allb.set == s], ["set"], "mAP4").assign(kind=k, x=x) for s, k, x in LV])
lv.to_csv(RUNS / "levels.csv", index=False)
say("\nmAP4 theo cường độ\n" + lv.round(3).to_string(index=False))
try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axs = plt.subplots(1, 2, figsize=(11, 4))
    for ax, kind, xl in zip(axs, ["mưa", "sương"], ["mưa (mm/h)", "tầm nhìn sương (m)"]):
        t = lv[lv.kind == kind].sort_values("x")
        for arm, col in zip("ANW", ["#888888", "#d08c2b", "#2b6cd0"]):
            ax.plot(t.x, t[arm], "o-", color=col, label={"A": "A: chỉ khô", "N": "N: nhiễu thường", "W": "W: mưa/sương mô phỏng"}[arm])
        if kind == "sương":
            ax.set_xticks(t.x)
            ax.set_xticklabels(["∞" if v == 0 else f"{1 / v:.0f}" for v in t.x])
        ax.set_xlabel(xl); ax.set_ylabel("mAP4 (trung bình 3 seed)"); ax.grid(alpha=.3); ax.legend()
    plt.tight_layout(); plt.savefig(RUNS / "levels.png", dpi=130)
except Exception as e:
    say("không vẽ được biểu đồ:", e)
say(f"XONG. Gửi lại thư mục {RUNS} (trừ */model.pt nếu nặng) cho Khai.")
