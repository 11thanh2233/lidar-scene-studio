"""pillarnet.py — detector BEV kiểu PointPillars + đầu CenterPoint, chỉ cần torch + numpy (không cần biên dịch).

Đọc gói do trainexp.py gen (hoặc weather) sinh ra. Mỗi lượt: train một nhánh (A: thật, C: thật + 50% bản đã chèn,
W: thật + 50% bản phủ thời tiết) rồi chấm trên mọi tập thử có trong gói (mọi thư mục không bắt đầu bằng train) và ghi res.json.

  python pillarnet.py train --pack pack --arm A --seed 1 --steps 12000 --out runs/A_s1
  python pillarnet.py report runs          # gộp mọi runs/*/res.json thành bảng
  python pillarnet.py check --pack pack    # tự kiểm mã hoá/giải mã nhãn
  python pillarnet.py demo --pack pack --models runs/A_s1/model.pt runs/C_s1/model.pt --out demo.png
"""
from __future__ import annotations

import argparse
import json
import math
import time
from collections import Counter
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

V, R = 0.2, 40.0              # cỡ pillar (m), tầm (m)
G = int(2 * R / V)            # 400 ô mỗi chiều
S = 2                         # đầu ra ở 1/2 độ phân giải: ô 0,4 m
H = G // S
Z0, Z1 = -5.0, 3.0
MAXOBJ = 160
MIN_PTS_EVAL = 5              # hộp thật ít hơn 5 điểm: không tính, phát hiện trùng nó cũng không bị phạt
THRS = (0.5, 1.0, 2.0)        # ngưỡng khoảng cách tâm BEV khi ghép (m), kiểu nuScenes
SCORE = 0.3                   # ngưỡng điểm cho recall và báo nhầm


# ---------------------------------------------------------------- dữ liệu
class Pack:
    def __init__(self, d: Path):
        m = json.load(open(d / "meta.json"))
        self.classes, self.frames = m["classes"], m["frames"]
        self.pts = np.memmap(d / "pts.bin", dtype=np.int16, mode="r").reshape(-1, 3)
        self.by_id = {f["id"]: i for i, f in enumerate(self.frames)}

    def get(self, i):
        f = self.frames[i]
        p = self.pts[f["off"]:f["off"] + f["n"]].astype(np.float32) / 100
        b = np.array(f["boxes"], np.float32).reshape(-1, 10)
        return p, b


def augment(p, b, rng):
    p, b = p.copy(), b.copy()
    th = rng.uniform(-math.pi / 4, math.pi / 4)
    c, s = math.cos(th), math.sin(th)
    rot = np.array([[c, -s], [s, c]], np.float32)
    p[:, :2] = p[:, :2] @ rot.T
    b[:, :2] = b[:, :2] @ rot.T
    b[:, 6] += th
    if rng.random() < 0.5:
        p[:, 1] *= -1
        b[:, 1] *= -1
        b[:, 6] *= -1
    k = rng.uniform(0.95, 1.05)
    p *= k
    b[:, :6] *= k
    return p, b


def targets(b, nc):
    """Heatmap Gauss tại tâm từng hộp + hồi quy [dx, dy, z, log l, log w, log h, sin, cos] tại ô tâm."""
    hm = np.zeros((nc, H, H), np.float32)
    reg = np.zeros((MAXOBJ, 8), np.float32)
    ind = np.zeros(MAXOBJ, np.int64)
    msk = np.zeros(MAXOBJ, np.float32)
    k = 0
    for x, y, z, l, w, h, yaw, c, n, _ in b:
        if n < 1 or abs(x) >= R or abs(y) >= R or k >= MAXOBJ:
            continue
        cx, cy = (x + R) / (V * S), (y + R) / (V * S)
        i, j = min(int(cx), H - 1), min(int(cy), H - 1)  # numpy 2: (x + R) / 0,4 ở float32 có thể làm tròn thành H
        r = max(2, round(max(l, w) / (V * S) / 4))
        sig = (2 * r + 1) / 6
        ii, jj = np.arange(max(0, i - r), min(H, i + r + 1)), np.arange(max(0, j - r), min(H, j + r + 1))
        g = np.exp(-((ii[:, None] - i) ** 2 + (jj[None] - j) ** 2) / (2 * sig ** 2))
        hm[int(c), ii[0]:ii[-1] + 1, jj[0]:jj[-1] + 1] = np.maximum(hm[int(c), ii[0]:ii[-1] + 1, jj[0]:jj[-1] + 1], g)
        reg[k] = [cx - i, cy - j, z, math.log(l), math.log(w), math.log(h), math.sin(yaw), math.cos(yaw)]
        ind[k], msk[k] = i * H + j, 1
        k += 1
    return hm, reg, ind, msk


class TrainSet(torch.utils.data.Dataset):
    def __init__(self, real: Path, ins: Path | None, seed: int, p_ins=0.5):
        self.real, self.ins_dir, self.seed, self.p_ins = Pack(real), ins, seed, p_ins
        self.ins = None
        self.calls = 0

    def __len__(self):
        return len(self.real.frames)

    def __getitem__(self, i):
        if self.ins_dir and self.ins is None:
            self.ins = Pack(self.ins_dir)  # mở trong tiến trình con (memmap không qua được pickle trên Windows)
        info = torch.utils.data.get_worker_info()
        self.calls += 1
        rng = np.random.default_rng([self.seed, i, self.calls, info.id if info else 0])
        src = self.real
        if self.ins is not None and rng.random() < self.p_ins:
            src, i = self.ins, self.ins.by_id[self.real.frames[i]["id"]]
        p, b = augment(*src.get(i), rng)
        return (torch.from_numpy(p),) + tuple(torch.from_numpy(t) for t in targets(b, len(self.real.classes)))


def collate(batch):
    pts = [torch.cat([p, torch.full((len(p), 1), k, dtype=p.dtype)], 1) for k, (p, *_) in enumerate(batch)]
    return (torch.cat(pts),) + tuple(torch.stack([t[i] for t in batch]) for i in range(1, 5))


# ---------------------------------------------------------------- mạng
def cbr(ci, co, s=1):
    return [nn.Conv2d(ci, co, 3, s, 1, bias=False), nn.BatchNorm2d(co), nn.ReLU(inplace=True)]


def block(ci, co, n, s):
    return nn.Sequential(*cbr(ci, co, s), *sum((cbr(co, co) for _ in range(n)), []))


class Net(nn.Module):
    def __init__(self, nc):
        super().__init__()
        self.pfn = nn.Sequential(nn.Linear(6, 32), nn.ReLU(), nn.Linear(32, 64), nn.ReLU())
        self.b1, self.b2, self.b3 = block(64, 64, 3, 2), block(64, 128, 5, 2), block(128, 256, 5, 2)
        self.u1 = nn.Sequential(nn.Conv2d(64, 128, 1, bias=False), nn.BatchNorm2d(128), nn.ReLU(inplace=True))
        self.u2 = nn.Sequential(nn.ConvTranspose2d(128, 128, 2, 2, bias=False), nn.BatchNorm2d(128), nn.ReLU(inplace=True))
        self.u3 = nn.Sequential(nn.ConvTranspose2d(256, 128, 4, 4, bias=False), nn.BatchNorm2d(128), nn.ReLU(inplace=True))
        self.neck = nn.Sequential(*cbr(384, 128))
        self.hm = nn.Sequential(*cbr(128, 64), nn.Conv2d(64, nc, 1))
        self.reg = nn.Sequential(*cbr(128, 64), nn.Conv2d(64, 8, 1))
        self.hm[-1].bias.data.fill_(-2.19)

    def forward(self, pts, nb):
        """pts: (N, 4) = x, y, z, chỉ số mẫu trong batch."""
        m = (pts[:, 0].abs() < R) & (pts[:, 1].abs() < R) & (pts[:, 2] > Z0) & (pts[:, 2] < Z1)
        pts = pts[m]
        ix, iy = ((pts[:, 0] + R) / V).long().clamp(0, G - 1), ((pts[:, 1] + R) / V).long().clamp(0, G - 1)
        idx = pts[:, 3].long() * G * G + ix * G + iy
        cnt = torch.zeros(nb * G * G, device=pts.device).index_add_(0, idx, torch.ones_like(pts[:, 2]))
        zm = torch.zeros(nb * G * G, device=pts.device).index_add_(0, idx, pts[:, 2]) / cnt.clamp(min=1)
        feat = torch.stack([pts[:, 0] / R, pts[:, 1] / R, pts[:, 2], (pts[:, 0] + R) / V - ix - 0.5,
                            (pts[:, 1] + R) / V - iy - 0.5, pts[:, 2] - zm[idx]], 1)
        f = self.pfn(feat)
        bev = torch.zeros(nb * G * G, 64, device=pts.device, dtype=f.dtype)
        bev = bev.scatter_reduce(0, idx[:, None].expand(-1, 64), f, "amax", include_self=True)
        x = bev.view(nb, G, G, 64).permute(0, 3, 1, 2).contiguous()
        x1 = self.b1(x)
        x2 = self.b2(x1)
        x3 = self.b3(x2)
        y = self.neck(torch.cat([self.u1(x1), self.u2(x2), self.u3(x3)], 1))
        return self.hm(y), self.reg(y)


def loss_fn(hm_p, reg_p, hm, reg, ind, msk):
    p = hm_p.float().sigmoid().clamp(1e-4, 1 - 1e-4)
    pos = hm.eq(1).float()
    npos = pos.sum().clamp(min=1)
    l_hm = -(pos * torch.log(p) * (1 - p) ** 2 + (1 - pos) * (1 - hm) ** 4 * p ** 2 * torch.log(1 - p)).sum() / npos
    rp = reg_p.float().flatten(2).gather(2, ind[:, None].expand(-1, 8, -1)).permute(0, 2, 1)
    l_reg = (F.l1_loss(rp, reg, reduction="none") * msk[..., None]).sum() / msk.sum().clamp(min=1)
    return l_hm + 0.25 * l_reg, l_hm.item(), l_reg.item()


# ---------------------------------------------------------------- suy luận + chấm
@torch.no_grad()
def detect(net, pack: Pack, dev, bs=8, topk=100, thr=0.05):
    net.eval()
    out = []
    for s in range(0, len(pack.frames), bs):
        ps = [torch.from_numpy(pack.get(i)[0]) for i in range(s, min(s + bs, len(pack.frames)))]
        pts = torch.cat([torch.cat([p, torch.full((len(p), 1), k)], 1) for k, p in enumerate(ps)]).to(dev)
        with torch.autocast(dev.type, enabled=dev.type == "cuda"):
            hm, reg = net(pts, len(ps))
        hm, reg = hm.float().sigmoid(), reg.float()
        keep = hm == F.max_pool2d(hm, 3, 1, 1)
        hm = hm * keep
        nc = hm.shape[1]
        sc, ix = hm.flatten(1).topk(topk)
        for k in range(len(ps)):
            dets = []
            for score, q in zip(sc[k].tolist(), ix[k].tolist()):
                if score < thr:
                    break
                c, cell = divmod(q, H * H)
                i, j = divmod(cell, H)
                r = reg[k, :, i, j].tolist()
                dets.append([(i + r[0]) * V * S - R, (j + r[1]) * V * S - R, r[2], math.exp(r[3]), math.exp(r[4]),
                             math.exp(r[5]), math.atan2(r[6], r[7]), c, score])
            out.append(dets)
    net.train()
    return out


def ap_of(tp, conf, npos):
    if npos == 0:
        return None
    o = np.argsort(-np.asarray(conf))
    tp = np.asarray(tp, float)[o]
    ctp, cfp = np.cumsum(tp), np.cumsum(1 - tp)
    rec, prec = ctp / npos, ctp / np.maximum(ctp + cfp, 1e-9)
    prec = np.maximum.accumulate(prec[::-1])[::-1]  # đường bao, kiểu VOC
    return float(np.sum(np.diff(np.concatenate([[0], rec])) * prec)) if len(rec) else 0.0


def slices_of(b):
    """Lát cắt của một nhãn thật: tầm, số điểm, thật/chèn. Tình huống khó thường là tổ hợp (xa + ít điểm)."""
    far, sparse = math.hypot(b[0], b[1]) >= 20, b[8] < 20
    return ["20-40m" if far else "0-20m", "5-19pts" if sparse else "20+pts", "syn" if b[9] else "real"] + \
        ["far_sparse"] * (far and sparse)


def score_set(pack: Pack, dets, nc):
    """AP và recall từng lớp, ghép theo khoảng cách tâm BEV; recall không phân lớp; số báo nhầm mỗi frame."""
    res = {}
    for c in range(nc):
        name = pack.classes[c]
        r, sn, sf = {}, {}, {}
        for thr in THRS:
            tp, conf, npos, found, nfound = [], [], 0, 0, 0
            for f, ds in zip(pack.frames, dets):
                gt = [b for b in f["boxes"] if b[7] == c and math.hypot(b[0], b[1]) < R]
                ok = [b for b in gt if b[8] >= MIN_PTS_EVAL]
                ign = [b for b in gt if b[8] < MIN_PTS_EVAL]
                npos += len(ok)
                used = [False] * len(ok)
                for d in sorted((d for d in ds if d[7] == c and math.hypot(d[0], d[1]) < R), key=lambda d: -d[8]):
                    dist = [math.hypot(d[0] - b[0], d[1] - b[1]) if not used[k] else 1e9 for k, b in enumerate(ok)]
                    k = int(np.argmin(dist)) if dist else -1
                    if k >= 0 and dist[k] <= thr:
                        used[k] = True
                        tp.append(1)
                        conf.append(d[8])
                    elif not any(math.hypot(d[0] - b[0], d[1] - b[1]) <= thr for b in ign):
                        tp.append(0)
                        conf.append(d[8])
                if thr == 1.0:  # recall ở ngưỡng điểm SCORE; recall không phân lớp: có phát hiện bất kỳ lớp nào trong 1 m
                    for b in ok:
                        nfound += any(d[8] >= SCORE and math.hypot(d[0] - b[0], d[1] - b[1]) <= 1.0 for d in ds)
                        hit = any(d[8] >= SCORE and d[7] == c and math.hypot(d[0] - b[0], d[1] - b[1]) <= 1.0 for d in ds)
                        found += hit
                        for sl in slices_of(b):
                            sn[sl] = sn.get(sl, 0) + 1
                            sf[sl] = sf.get(sl, 0) + hit
            r[f"ap@{thr}"] = ap_of(tp, conf, npos)
            if thr == 1.0:
                r.update(n=npos, recall=found / npos if npos else None, recall_any=nfound / npos if npos else None)
        aps = [r[f"ap@{t}"] for t in THRS]
        r["ap"] = None if aps[0] is None else float(np.mean(aps))
        r["fp_per_frame"] = sum(d[7] == c and d[8] >= SCORE for ds in dets for d in ds) / max(len(dets), 1)
        r["slices"] = {sl: {"n": sn[sl], "recall": sf[sl] / sn[sl]} for sl in sorted(sn)}
        res[name] = r
    return res


# ---------------------------------------------------------------- train
def train(a):
    torch.manual_seed(a.seed)
    np.random.seed(a.seed)
    dev = torch.device(a.device if a.device else ("cuda" if torch.cuda.is_available() else "cpu"))
    ds = TrainSet(a.pack / "train_real", a.pack / "train_ins" if a.arm != "A" else None, a.seed, a.p_ins)
    nc = len(ds.real.classes)
    dl = torch.utils.data.DataLoader(ds, batch_size=a.bs, shuffle=True, num_workers=a.workers, collate_fn=collate,
                                     drop_last=True, persistent_workers=a.workers > 0,
                                     generator=torch.Generator().manual_seed(a.seed))
    net = Net(nc).to(dev)
    opt = torch.optim.AdamW(net.parameters(), lr=a.lr, weight_decay=0.01)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, a.lr, total_steps=a.steps, pct_start=0.3)
    scaler = getattr(torch.amp, "GradScaler", torch.cuda.amp.GradScaler)(enabled=dev.type == "cuda")
    a.out.mkdir(parents=True, exist_ok=True)
    log = open(a.out / "log.txt", "a")
    step, t0 = 0, time.time()
    while step < a.steps:
        for pts, hm, reg, ind, msk in dl:
            pts, hm, reg, ind, msk = (t.to(dev, non_blocking=True) for t in (pts, hm, reg, ind, msk))
            with torch.autocast(dev.type, enabled=dev.type == "cuda"):
                hm_p, reg_p = net(pts, hm.shape[0])
            loss, lh, lr_ = loss_fn(hm_p, reg_p, hm, reg, ind, msk)
            opt.zero_grad(set_to_none=True)
            scaler.scale(loss).backward()
            scaler.unscale_(opt)
            nn.utils.clip_grad_norm_(net.parameters(), 35)
            scaler.step(opt)
            scaler.update()
            sched.step()
            step += 1
            if step % 50 == 0 or step == a.steps:
                msg = f"step {step}/{a.steps} hm {lh:.3f} reg {lr_:.3f} {(time.time() - t0) / step:.3f}s/step"
                print(msg, flush=True)
                log.write(msg + "\n")
                log.flush()
            if step >= a.steps:
                break
    torch.save(net.state_dict(), a.out / "model.pt")
    res = {"arm": a.arm, "seed": a.seed, "steps": a.steps, "p_ins": a.p_ins, "train_s": round(time.time() - t0)}
    for name in sorted(d.name for d in a.pack.iterdir() if (d / "meta.json").exists() and not d.name.startswith("train")):
        pk = Pack(a.pack / name)
        res[name] = score_set(pk, detect(net, pk, dev), nc)
    json.dump(res, open(a.out / "res.json", "w"), indent=1)
    print(json.dumps({k: v for k, v in res.items() if not isinstance(v, dict)}), flush=True)


def check(a):
    """Tự kiểm: mã hoá nhãn thành heatmap + hồi quy rồi giải mã lại phải ra đúng các hộp (AP = 1 mọi lớp)."""
    pk = Pack(a.pack / ("test_syn" if (a.pack / "test_syn").exists() else "test_real"))

    class Oracle(nn.Module):
        i = 0

        def forward(self, pts, nb):
            hms, regs = [], []
            for k in range(nb):
                hm, reg, ind, msk = targets(pk.get(self.i + k)[1], len(pk.classes))
                rm = np.zeros((8, H * H), np.float32)
                rm[:, ind[msk > 0]] = reg[msk > 0].T
                hms.append(torch.logit(torch.from_numpy(hm).clamp(1e-6, 1 - 1e-6)))
                regs.append(torch.from_numpy(rm).view(8, H, H))
            self.i += nb
            return torch.stack(hms), torch.stack(regs)

    res = score_set(pk, detect(Oracle(), pk, torch.device("cpu"), thr=0.5), len(pk.classes))
    assert all(r["ap@0.5"] is None or abs(r["ap@0.5"] - 1) < 1e-9 for r in res.values()), res
    print("OK", {c: r["n"] for c, r in res.items()})
    # Phân bố nhãn được chấm (≥ MIN_PTS_EVAL điểm, trong R): vật sinh dồn về gần hay lệch lớp thì thấy ở đây
    print("tập | loại | n | 0-20m | 20-40m | 5-19 điểm | lớp")
    for d in sorted(x for x in a.pack.iterdir() if (x / "meta.json").exists()):
        pk = Pack(d)
        for kind in (0, 1):
            bs = [b for f in pk.frames for b in f["boxes"]
                  if bool(b[9]) == kind and b[8] >= MIN_PTS_EVAL and math.hypot(b[0], b[1]) < R]
            if bs:
                near = sum(math.hypot(b[0], b[1]) < 20 for b in bs) / len(bs)
                sparse = sum(b[8] < 20 for b in bs) / len(bs)
                cls = dict(Counter(pk.classes[int(b[7])] for b in bs).most_common(4))
                print(f"{d.name} | {'sinh' if kind else 'thật'} | {len(bs)} | {near:.0%} | {1 - near:.0%} | {sparse:.0%} | {cls}")


# ---------------------------------------------------------------- detector pretrained (mmdet3d)
MM_TO = {"car": "car", "truck": "truck", "bus": "truck", "trailer": "truck", "construction_vehicle": "truck",
         "pedestrian": "pedestrian", "bicycle": "cyclist", "motorcycle": "cyclist"}  # rào, cọc tiêu: bỏ
MM_CFG = "pointpillars/pointpillars_hv_fpn_sbn-all_8xb4-2x_nus-3d.py"


def pretrained(a):
    """PointPillars-FPN của mmdet3d, train trên split train của toàn bộ nuScenes, chấm trên cùng tập thử, cùng thước đo.
    Nó không có lớp child/cattle, nên với hai lớp đó chỉ recall_any (bắt được dưới lớp bất kỳ) có nghĩa.
    Phần lớn scene của test_real/test_syn nằm trong split train của nuScenes, tức detector đã thấy chúng: kết quả còn
    được tính riêng trên các scene thuộc split val (khoá *_unseen)."""
    import mmdet3d
    from mmdet3d.apis import init_model
    from mmdet3d.structures import Box3DMode, Det3DDataSample, LiDARInstance3DBoxes
    from nuscenes.utils.splits import create_splits_scenes

    dev = a.device or "cpu"
    model = init_model(str(Path(mmdet3d.__file__).parent / ".mim" / "configs" / MM_CFG), str(a.ckpt), device=dev)
    names = model.dataset_meta["classes"]
    seen = set(create_splits_scenes()["train"])
    res = {"arm": "P", "ckpt": a.ckpt.name}
    for name in a.sets:
        pk, dets, t0 = Pack(a.pack / name), [], time.time()
        for i in range(len(pk.frames)):
            p = pk.get(i)[0]
            p = np.concatenate([p, np.zeros((len(p), 1), np.float32)], 1)  # x, y, z, Δt = 0 (một sweep)
            sample = Det3DDataSample(metainfo=dict(box_type_3d=LiDARInstance3DBoxes, box_mode_3d=Box3DMode.LIDAR))
            with torch.no_grad():
                r = model.test_step(dict(inputs=dict(points=[torch.from_numpy(p).to(dev)]), data_samples=[sample]))[0]
            r = r.pred_instances_3d
            dets.append([[*bb[:7].tolist(), pk.classes.index(MM_TO[names[int(c)]]), float(s)]
                         for bb, s, c in zip(r.bboxes_3d.tensor.cpu().numpy(), r.scores_3d.cpu().numpy(),
                                             r.labels_3d.cpu().numpy()) if s >= 0.05 and names[int(c)] in MM_TO])
        res[name] = score_set(pk, dets, len(pk.classes))
        if a.save_dets:
            json.dump(dets, open(a.save_dets / f"dets_{name}.json", "w"))
        keep = [k for k, f in enumerate(pk.frames) if f["scene"] not in seen]
        if len(keep) < len(pk.frames):
            sub = Pack.__new__(Pack)
            sub.__dict__.update(pk.__dict__, frames=[pk.frames[k] for k in keep])
            res[name + "_unseen"] = score_set(sub, [dets[k] for k in keep], len(pk.classes))
        print(f"{name}: {len(pk.frames)} frame ({len(keep)} chưa thấy), {time.time() - t0:.0f} s", flush=True)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    json.dump(res, open(a.out, "w"), indent=1)
    for s in a.sets:
        for k in (s, s + "_unseen"):
            if k in res:
                print(k, {c: {m: None if v is None else round(v, 3) for m, v in r.items()
                              if m in ("ap", "recall_any", "n")} for c, r in res[k].items()})


# ---------------------------------------------------------------- demo
COLOR = {"car": "tab:blue", "truck": "tab:purple", "pedestrian": "tab:green", "child": "tab:orange",
         "cattle": "tab:red", "cyclist": "tab:cyan"}


def corners(x, y, l, w, yaw):
    c, s = math.cos(yaw), math.sin(yaw)
    return [(x + c * dx - s * dy, y + s * dx + c * dy) for dx, dy in
            ((l / 2, w / 2), (l / 2, -w / 2), (-l / 2, -w / 2), (-l / 2, w / 2), (l / 2, w / 2))]


def pick_frame(pk: Pack):
    """Frame đầu tiên (theo id) có nhiều trẻ em + trâu bò rõ nhất (≥ 5 điểm, trong 25 m). Chọn theo nhãn, không theo
    kết quả model, để demo không phải là ca được lựa cho đẹp."""
    want = {pk.classes.index(c) for c in ("child", "cattle")}
    n = [sum(b[7] in want and b[8] >= MIN_PTS_EVAL and math.hypot(b[0], b[1]) < 25 for b in f["boxes"])
         for f in pk.frames]
    return int(np.argmax(n))


def demo(a):
    """Nạp các model.pt có sẵn, chạy trên một frame, vẽ ảnh nhìn từ trên xuống cạnh nhau và in vật nào bắt được."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    dev = torch.device(a.device if a.device else ("cuda" if torch.cuda.is_available() else "cpu"))
    pk = Pack(a.pack / a.set)
    i = pk.by_id[a.frame] if a.frame else pick_frame(pk)
    one = Pack.__new__(Pack)
    one.__dict__.update(pk.__dict__, frames=[pk.frames[i]])
    p, gt = pk.get(i)
    gt = [b for b in gt.tolist() if b[8] >= 1 and math.hypot(b[0], b[1]) < a.range]
    show = [b for b in gt if pk.classes[int(b[7])] in ("child", "cattle")]  # vật cần chứng minh: trẻ em, trâu bò
    fig, axes = plt.subplots(1, len(a.models), figsize=(8 * len(a.models), 8.5), squeeze=False)
    print(f"frame {pk.frames[i]['id']} ({pk.frames[i]['scene']}), tập {a.set}")
    for ax, mp in zip(axes[0], a.models):
        net = Net(len(pk.classes)).to(dev)
        net.load_state_dict(torch.load(mp, map_location=dev))
        dets = [d for d in detect(net, one, dev)[0] if d[8] >= a.score and math.hypot(d[0], d[1]) < a.range]
        name = f"{mp.parent.name}/{mp.name}"
        hit = 0
        for b in show:
            near = [d for d in dets if math.hypot(d[0] - b[0], d[1] - b[1]) <= 1.0]
            best = max(near, key=lambda d: d[8], default=None)
            ok = best is not None and best[7] == b[7]
            hit += ok
            got = "không thấy" if best is None else f"{pk.classes[int(best[7])]} {best[8]:.2f}"
            print(f"  {name:20} {pk.classes[int(b[7])]:7} ({b[0]:6.1f},{b[1]:6.1f}) {int(b[8]):4} điểm -> {got}"
                  f"{'  ĐÚNG' if ok else ''}")
        m = (np.abs(p[:, 0]) < a.range) & (np.abs(p[:, 1]) < a.range)
        # trục dọc = x (hướng xe chạy), trục ngang = y đảo chiều (trái xe ở bên trái ảnh): đọc số như in ra
        ax.scatter(p[m, 1], p[m, 0], s=0.2, c="0.55", linewidths=0)
        for b in gt:
            xy = corners(b[0], b[1], b[3], b[4], b[6])
            ax.plot([q[1] for q in xy], [q[0] for q in xy], "--", lw=1.2, color=COLOR[pk.classes[int(b[7])]])
        for b in show:  # vòng tròn để vật nhỏ nhìn thấy được ở tỉ lệ 60 m
            ax.add_patch(plt.Circle((b[1], b[0]), 1.8, fill=False, ls=":", lw=1.5, color=COLOR[pk.classes[int(b[7])]]))
        for d in dets:
            xy = corners(d[0], d[1], d[3], d[4], d[6])
            col = COLOR[pk.classes[int(d[7])]]
            ax.plot([q[1] for q in xy], [q[0] for q in xy], "-", lw=2, color=col)
            if pk.classes[int(d[7])] in ("child", "cattle"):
                ax.text(d[1] - 0.8, d[0], f"{pk.classes[int(d[7])]} {d[8]:.2f}", fontsize=8, color=col)
        ax.plot(0, 0, "k^", ms=8)
        ax.set_xlim(a.range, -a.range)
        ax.set_xlabel("y (m), dương = bên trái xe")
        ax.set_ylabel("x (m), dương = phía trước xe")
        ax.set_ylim(-a.range, a.range)
        ax.set_aspect("equal")
        ax.set_title(f"{name}: bắt đúng {hit}/{len(show)} trẻ em + trâu bò (điểm ≥ {a.score})")
    handles = [plt.Line2D([], [], color=c, lw=2, label=k) for k, c in COLOR.items()]
    handles += [plt.Line2D([], [], color="k", ls="--", label="nhãn thật / vật chèn"),
                plt.Line2D([], [], color="k", lw=2, label="model phát hiện")]
    fig.legend(handles=handles, loc="lower center", ncol=min(len(handles), 4 * len(a.models)), frameon=False)
    fig.suptitle(f"{a.set} · frame {pk.frames[i]['id'][:12]} · {pk.frames[i]['scene']}")
    fig.tight_layout(rect=(0, 0.08 if len(a.models) > 1 else 0.1, 1, 0.97))
    fig.savefig(a.out, dpi=110)
    print("ảnh:", a.out)


# ---------------------------------------------------------------- báo cáo
def report(a):
    runs = [json.load(open(p)) for p in sorted(a.runs.glob("*/res.json"))]
    arms = sorted({r["arm"] for r in runs})
    lines = []
    rows = [("test_syn", "cattle", "ap"), ("test_syn", "cattle", "recall"), ("test_syn", "cattle", "recall_any"),
            ("test_syn", "child", "ap"), ("test_syn", "child", "recall"), ("test_syn", "child", "recall_any"),
            ("child_real", "child", "ap"), ("child_real", "child", "recall"), ("child_real", "child", "recall_any"),
            ("test_real", "cattle", "fp_per_frame"), ("test_real", "child", "fp_per_frame")]
    rows += [("test_real", c, "ap") for c in ("car", "truck", "pedestrian", "cyclist")]
    rows += [("child_real", "pedestrian", "ap")]
    rows += [(s, c, "ap") for s in ("test_rain_real", "test_rain_syn", "test_fog_syn") for c in ("car", "truck", "pedestrian", "cyclist")]
    # Tiêu chí báo nhầm và lát cắt khó (xa, ít điểm) của lớp thường, trên tập thật
    rows += [(s, c, m) for s in ("test_real", "test_rain_real") for c in ("car", "pedestrian")
             for m in ("fp_per_frame", "recall@0-20m", "recall@20-40m", "recall@far_sparse")]

    def val(r, s, c, m):
        q = r[s][c]
        if m.startswith("recall@"):
            sl = q.get("slices", {}).get(m[7:])
            return sl and sl["recall"], sl and sl["n"]
        return q[m], q["n"]

    # gói thời tiết không có test_syn, child_real; res.json cũ không có lát cắt
    rows = [x for x in rows if any(x[0] in r and val(r, *x)[0] is not None for r in runs)]

    lines.append("Tập có đuôi `_syn` là dữ liệu sinh: chỉ để chẩn đoán, kết luận dựa trên tập thật "
                 "(test_real, test_rain_real, child_real).\n")
    lines.append("| tập | lớp | chỉ số | " + " | ".join(f"{x} (từng seed)" for x in arms) + " |")
    lines.append("|---|---|---|" + "---|" * len(arms))
    for s, c, m in rows:
        cells = []
        for arm in arms:
            v = [val(r, s, c, m)[0] for r in runs if r["arm"] == arm and s in r]
            v = [x for x in v if x is not None]
            cells.append(f"{np.mean(v):.3f} ({', '.join(f'{x:.3f}' for x in v)})" if v else "—")
        n = next((val(r, s, c, m)[1] for r in runs if s in r), "")
        lines.append(f"| {s} | {c} (n={n}) | {m} | " + " | ".join(cells) + " |")
    print("\n".join(lines))
    (a.runs / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("train")
    t.add_argument("--pack", type=Path, required=True)
    t.add_argument("--arm", choices=["A", "C", "W", "N"], required=True, help="A thật; C thật + vật chèn; W thật + thời tiết (đều đọc train_ins)")
    t.add_argument("--seed", type=int, default=1)
    t.add_argument("--steps", type=int, default=12000)
    t.add_argument("--bs", type=int, default=4)
    t.add_argument("--lr", type=float, default=2e-3)
    t.add_argument("--workers", type=int, default=4)
    t.add_argument("--p-ins", type=float, default=0.5, help="tỉ lệ frame train được thay bằng bản sinh (nhánh C/W)")
    t.add_argument("--device")
    t.add_argument("--out", type=Path, required=True)
    c = sub.add_parser("check")
    c.add_argument("--pack", type=Path, required=True)
    r = sub.add_parser("report")
    r.add_argument("runs", type=Path)
    q = sub.add_parser("pretrained")
    q.add_argument("--pack", type=Path, required=True)
    q.add_argument("--ckpt", type=Path, required=True, help="vd ../../../mmdet3d-ckpt/pp_fpn_nus.pth")
    q.add_argument("--sets", nargs="+", default=["test_real", "test_syn", "child_real"])
    q.add_argument("--device")
    q.add_argument("--save-dets", type=Path, help="thư mục ghi phát hiện thô từng frame")
    q.add_argument("--out", type=Path, default=Path("runs/P/res.json"))
    d = sub.add_parser("demo")
    d.add_argument("--pack", type=Path, required=True)
    d.add_argument("--models", type=Path, nargs="+", required=True, help="vd runs/A_s1/model.pt runs/C_s1/model.pt")
    d.add_argument("--set", default="test_syn", choices=["test_syn", "test_real", "child_real"])
    d.add_argument("--frame", help="id frame; bỏ trống: frame đầu tiên có 3 vật chèn rõ (chọn theo nhãn)")
    d.add_argument("--score", type=float, default=SCORE)
    d.add_argument("--range", type=float, default=30.0, help="nửa cạnh vùng vẽ (m)")
    d.add_argument("--device")
    d.add_argument("--out", type=Path, default=Path("demo.png"))
    a = ap.parse_args()
    {"train": train, "check": check, "report": report, "demo": demo, "pretrained": pretrained}[a.cmd](a)
