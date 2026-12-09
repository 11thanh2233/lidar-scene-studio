"""ana.py — chấm lại các model đã train theo khoảng cách và theo cường độ thời tiết.

  python ana.py --model runs/A_s1/model.pt --arm A --seed 1 --sets PACK/test_real ... --out ana/A_s1.json
Theo khoảng cách: hộp thật ngoài khoảng đang xét được coi là "bỏ qua" (phát hiện trùng nó không bị phạt), phát hiện
chỉ lấy trong khoảng. Cùng thước đo AP của pillarnet.score_set.
"""
import sys
import os
sys.path.insert(0, os.environ.get("LSS_DIR", "/kaggle/tmp/lss"))
import argparse, json, math, time
from pathlib import Path
import torch
import pillarnet as P

BINS = [(0, 20), (20, 30), (30, 40)]
BIN_SETS = {"test_real", "test_rain_real", "test_rain_syn", "test_fog_syn"}


def score_bin(pk, dets, nc, r0, r1):
    sub = P.Pack.__new__(P.Pack)
    sub.__dict__.update(pk.__dict__)
    frames = []
    for f in pk.frames:
        bx = [list(b) for b in f["boxes"]]
        for b in bx:
            if not (r0 <= math.hypot(b[0], b[1]) < r1):
                b[8] = 0          # ngoài khoảng: thành hộp "bỏ qua"
        frames.append(dict(f, boxes=bx))
    sub.frames = frames
    dd = [[d for d in ds if r0 <= math.hypot(d[0], d[1]) < r1] for ds in dets]
    return P.score_set(sub, dd, nc)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", type=Path, required=True)
    ap.add_argument("--arm", required=True)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--sets", type=Path, nargs="+", required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    pk0 = P.Pack(a.sets[0])
    nc = len(pk0.classes)
    net = P.Net(nc).to(dev)
    net.load_state_dict(torch.load(a.model, map_location=dev))
    res = {"arm": a.arm, "seed": a.seed}
    for d in a.sets:
        t0 = time.time()
        pk = P.Pack(d)
        dets = P.detect(net, pk, dev)
        res[d.name] = {"all": P.score_set(pk, dets, nc)}
        if d.name in BIN_SETS:
            for r0, r1 in BINS:
                res[d.name][f"{r0}-{r1}m"] = score_bin(pk, dets, nc, r0, r1)
        print(f"{a.arm} s{a.seed} {d.name}: {time.time() - t0:.0f} s", flush=True)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    json.dump(res, open(a.out, "w"))
