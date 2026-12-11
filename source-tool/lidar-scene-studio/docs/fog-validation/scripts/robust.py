"""robust.py — phân tích có kiểm soát nhiễu (làm SAU khi thấy dữ liệu, xem 02_… trong báo cáo).

Chọn frame theo nhãn từng frame của STF (labeltool_labels_refined): ban ngày, không mưa/tuyết, mặt đường khô,
ngoại ô hoặc cao tốc; HDL-64 chỉ lấy cấu hình C. Sương thật = denseFog; trời quang = fog.no.
Ba thước đo ít phụ thuộc cảnh:
  G  tỉ lệ tia chạm mặt đường phía trước (±30°) theo khoảng cách dự kiến của từng vòng tia;
  O  số điểm trên xe con có nhãn theo khoảng cách;
  M1w đường cong số điểm theo khoảng cách, trời quang gán trọng số cho cùng tỉ lệ ngoại ô/cao tốc với tập sương.

  python -X utf8 robust.py measure --sensor hdl64 --out D:/stf/feat/rob_hdl64.pkl
  python -X utf8 robust.py report  --feat D:/stf/feat --out ../data/robust
"""
from __future__ import annotations

import argparse
import csv
import json
import pickle
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fogval  # noqa: E402
import stf  # noqa: E402
import weather  # noqa: E402
from core import Ground, in_box  # noqa: E402

V_GRID = fogval.GRID["tool"]
RHO_GRID = [0.05, 0.1, 0.2, 0.3, 0.5]          # 0,05 = giá trị hiện tại của weather.RHO_MIN
GBINS = np.array([4, 6, 8, 10, 13, 16, 20, 25, 30, 40, 60])
SECTOR = np.radians(30)
NAZ = 60


def label(fid):
    p = stf.DATA / "labeltool_labels_refined" / f"{fid}.json"
    return json.load(open(p, encoding="utf-8")) if p.exists() else None


def condition(L):
    if not L or not L["daytime"]["day"] or not L["precipitation"]["no"] or not L["roadState"]["dry"]:
        return None
    infra = [k for k, v in L["infrastructure"].items() if v]
    if infra[:1] not in (["suburban"], ["highway"]):
        return None
    fog = "dense" if L["fog"]["yes"]["denseFog"] else "light" if L["fog"]["yes"]["lightFog"] else "clear" if L["fog"]["no"] else None
    return (fog, infra[0]) if fog else None


def ring_elev(sensor, fids):
    """Góc ngẩng trung vị của từng vòng tia (cột ring), đo trên frame trời quang."""
    acc = {}
    for f in fids[:40]:
        p = np.fromfile(stf.DATA / stf.LIDAR[sensor][0] / f"{f}.bin", np.float32).reshape(-1, 5)
        el = np.degrees(np.arctan2(p[:, 2], np.hypot(p[:, 0], p[:, 1])))
        for k in np.unique(p[:, 4]).astype(int):
            acc.setdefault(k, []).append(np.median(el[p[:, 4] == k]))
    return {k: float(np.median(v)) for k, v in acc.items()}


def ground_curve(p, elev):
    """Mỗi vòng tia hướng xuống: tỉ lệ ô phương vị (±30° phía trước) có điểm mặt đường gần khoảng cách dự kiến."""
    az = np.arctan2(p[:, 1], p[:, 0])
    rxy = np.hypot(p[:, 0], p[:, 1])
    fw = np.abs(az) < SECTOR
    zz = p[fw & (rxy > 5) & (rxy < 20), 2]
    if len(zz) < 30:
        return None
    z0 = np.percentile(zz, 10)
    h = -z0
    out = {}
    ok = fw & (p[:, 2] < z0 + 0.25)
    abin = ((az + SECTOR) / (2 * SECTOR) * NAZ).astype(int)
    for k, e in elev.items():
        if e > -0.5:
            continue
        rk = h / np.tan(np.radians(-e))
        if not GBINS[0] <= rk < GBINS[-1]:
            continue
        m = ok & (p[:, 4].astype(int) == k) & (np.abs(rxy - rk) < 0.25 * rk)
        out[k] = (rk, len(np.unique(abin[m])) / NAZ)
    return out


def feats(p, bx, elev):
    hist, obj = fogval.features(p[:, :4], bx)
    obj = obj[obj[:, 0] == 0] if len(obj) else obj        # chỉ xe con
    return hist, obj, ground_curve(p, elev)


def job(arg):
    fid, sensor, simulate, elev = arg
    p = np.fromfile(stf.DATA / stf.LIDAR[sensor][0] / f"{fid}.bin", np.float32).reshape(-1, 5)
    p = p[np.isfinite(p).all(1)].copy()
    bx = stf.boxes(fid, sensor)
    res = {("real", 0, 0): feats(p, bx, elev)}
    if simulate:
        ground = np.abs(Ground(p, bx).h) < 0.15
        for rho in RHO_GRID:
            weather.RHO_MIN = rho
            for v in V_GRID:
                res[("tool", v, rho)] = feats(fogval.tool_fog(p, v, fogval.seed(fid, "tool", v, rho), ground), bx, elev)
                res[("tool_att", v, rho)] = feats(fogval.tool_fog(p, v, fogval.seed(fid, "att", v, rho), ground, False), bx, elev)
        weather.RHO_MIN = 0.05
        for b in fogval.GRID["stf"]:
            res[("stf", b, 0)] = feats(fogval.stf_fog(p, b, fogval.seed(fid, "stf", b)), bx, elev)
        for q in fogval.GRID["naive"]:
            res[("naive", q, 0)] = feats(fogval.naive(p, q, fogval.seed(fid, "naive", q)), bx, elev)
    return fid, res


def measure(sensor, out, procs):
    cand = {}
    for p in sorted((stf.DATA / "labeltool_labels_refined").glob("*.json")):
        c = condition(json.load(open(p, encoding="utf-8")))
        if c and (stf.DATA / stf.LIDAR[sensor][0] / f"{p.stem}.bin").exists():
            cand[p.stem] = c
    with Pool(procs) as pool:
        if sensor == "hdl64":
            f = sorted(cand)
            cand = {x: cand[x] for x, ok in zip(f, pool.map(fogval.config_c, f, chunksize=16)) if ok}
        clear = [f for f, c in cand.items() if c[0] == "clear"]
        elev = ring_elev(sensor, clear)
        feat = {}
        for i, (fid, res) in enumerate(pool.imap(job, [(f, sensor, c[0] == "clear", elev) for f, c in cand.items()
                                                       if c[0] in ("clear", "dense", "light")], chunksize=2)):
            feat[fid] = res
            if i % 100 == 0:
                print(i, len(cand), flush=True)
    pickle.dump({"sensor": sensor, "cond": cand, "elev": elev, "feat": feat}, open(out, "wb"))
    print("ghi", out, {k: sum(c[0] == k for c in cand.values()) for k in ("dense", "light", "clear")})


# ------------------------------------------------------------ phân tích
def gcurve(items):
    """Trung bình tỉ lệ chạm đường theo bin khoảng cách."""
    acc = [[] for _ in range(len(GBINS) - 1)]
    for g, w in items:
        if not g:
            continue
        for rk, v in g.values():
            acc[np.searchsorted(GBINS, rk, "right") - 1].append((v, w))
    return np.array([np.average([a for a, _ in x], weights=[b for _, b in x]) if sum(b for _, b in x) > 0 else np.nan for x in acc])


def ocurve(items, bins=(0, 10, 20, 30, 50)):
    o = [(obj, w) for obj, w in items if len(obj)]
    if not o:
        return np.full(len(bins) - 1, np.nan), np.zeros(len(bins) - 1)
    O = np.vstack([x for x, _ in o])
    W = np.concatenate([np.full(len(x), w) for x, w in o])
    k = np.searchsorted(bins, O[:, 1], "right") - 1
    m = np.array([np.average(O[k == i, 2], weights=W[k == i]) if W[k == i].sum() > 0 else np.nan for i in range(len(bins) - 1)])
    return m, np.bincount(k, minlength=len(bins) - 1)[:len(bins) - 1]


def hcurve(items):
    w = [w for _, w in items]
    return np.average(np.array([h for h, _ in items]), axis=0, weights=w) if sum(w) > 0 else np.full(len(fogval.BINS) - 1, np.nan)


def dist(a, b, eps):
    m = np.isfinite(a) & np.isfinite(b)
    return float(np.mean(np.abs(np.log((a[m] + eps) / (b[m] + eps))))) if m.any() else np.nan


class Data:
    def __init__(self, d):
        self.d = d
        self.seq = {f: stf.seq(f) for f in d["feat"]}

    def frames(self, cond, half):
        return [f for f, c in self.d["cond"].items() if c[0] == cond and stf.half(f) == half and f in self.d["feat"]]

    def weights(self, fog, clear):
        """Trọng số trời quang để tỉ lệ ngoại ô/cao tốc bằng tập sương."""
        cf = [self.d["cond"][f][1] for f in fog]
        cc = [self.d["cond"][f][1] for f in clear]
        w = {}
        for k in ("suburban", "highway"):
            pf, pc = cf.count(k) / max(len(cf), 1), cc.count(k) / max(len(cc), 1)
            w[k] = pf / pc if pc else 0.0
        return [w[c] for c in cc]

    def metrics(self, fog, clear, key, wts):
        F = self.d["feat"]
        G = dist(gcurve([(F[f][key][2], w) for f, w in zip(clear, wts)]), gcurve([(F[f][("real", 0, 0)][2], 1) for f in fog]), 0.01)
        oa, na = ocurve([(F[f][key][1], w) for f, w in zip(clear, wts)])
        ob, nb = ocurve([(F[f][("real", 0, 0)][1], 1) for f in fog])
        ok = (na >= 20) & (nb >= 20)
        O = dist(oa[ok], ob[ok], 0.5) if ok.any() else np.nan
        M = dist(hcurve([(F[f][key][0], w) for f, w in zip(clear, wts)]), hcurve([(F[f][("real", 0, 0)][0], 1) for f in fog]), 0.5)
        return G, O, M


def keys(d):
    k = next(iter(v for v in d["feat"].values() if len(v) > 1))
    return sorted(k.keys(), key=str)


def boot(fr, rng):
    s = np.array([stf.seq(f) for f in fr])
    u = np.unique(s)
    pick = rng.choice(u, len(u))
    return [f for q in pick for f in np.array(fr)[s == q]]


def report(feat_dir, out, nb):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(1)
    rows, fits, curves = [], [], []
    for sensor in ("hdl64", "vlp32"):
        D = Data(pickle.load(open(Path(feat_dir) / f"rob_{sensor}.pkl", "rb")))
        K = keys(D.d)
        for fog_cond in ("dense",):
            fog0, cl0 = D.frames(fog_cond, 0), D.frames("clear", 0)
            fog1, cl1 = D.frames(fog_cond, 1), D.frames("clear", 1)
            w0, w1 = D.weights(fog0, cl0), D.weights(fog1, cl1)
            sc = {k: D.metrics(fog0, cl0, k, w0) for k in K}
            best = {}
            for arm in ("tool", "tool_att", "stf", "naive"):
                for mi, mname in enumerate(("G", "O", "M1w")):
                    cand = {k: v[mi] for k, v in sc.items() if k[0] == arm and (arm not in ("tool", "tool_att") or k[2] == 0.05)}
                    best[(arm, mname)] = min(cand, key=lambda k: cand[k] if np.isfinite(cand[k]) else 9)
                if arm in ("tool", "tool_att"):       # hiệu chỉnh 2 tham số (V, RHO_MIN), theo G
                    cand = {k: v[0] for k, v in sc.items() if k[0] == arm}
                    best[(arm + "_cal", "G")] = min(cand, key=cand.get)
            for (arm, mname), k in best.items():
                fits.append({"sensor": sensor, "fog": fog_cond, "arm": arm, "fit_on": mname, "param": k[1], "rho_min": k[2],
                             "n_fit_fog": len(fog0), "n_fit_clear": len(cl0), "fit_value": round(sc[k][["G", "O", "M1w"].index(mname)], 4)})
            for k in K:
                curves.append({"sensor": sensor, "arm": k[0], "param": k[1], "rho_min": k[2],
                               **{m: round(v, 4) for m, v in zip(("G_fit", "O_fit", "M1w_fit"), sc[k])}})
            # nửa kiểm tra: mỗi nhánh dùng tham số khớp theo G (chính), "none" là trời quang
            arms = {"none": ("real", 0, 0)}
            for arm in ("naive", "tool", "tool_att", "stf"):
                arms[arm] = best[(arm, "G")]
            arms["tool_cal"] = best[("tool_cal", "G")]
            arms["tool_att_cal"] = best[("tool_att_cal", "G")]
            point = {a: D.metrics(fog1, cl1, k, w1) for a, k in arms.items()}
            bs = {a: [] for a in arms}
            for _ in range(nb):
                f1, c1 = boot(fog1, rng), boot(cl1, rng)
                wb = D.weights(f1, c1)
                for a, k in arms.items():
                    bs[a].append(D.metrics(f1, c1, k, wb))
            bs = {a: np.array(v) for a, v in bs.items()}
            for a, k in arms.items():
                r = {"sensor": sensor, "fog": fog_cond, "arm": a, "param": k[1], "rho_min": k[2],
                     "n_test_fog": len(fog1), "n_test_clear": len(cl1)}
                for i, m in enumerate(("G", "O", "M1w")):
                    r[m] = round(point[a][i], 4)
                    if a != "tool":
                        dlt = bs[a][:, i] - bs["tool"][:, i]
                        dlt = dlt[np.isfinite(dlt)]
                        r[f"d{m}_vs_tool_ci"] = "%.3f–%.3f" % tuple(np.percentile(dlt, [2.5, 97.5])) if len(dlt) else ""
                    if a != "tool_cal":
                        dlt = bs[a][:, i] - bs["tool_cal"][:, i]
                        dlt = dlt[np.isfinite(dlt)]
                        r[f"d{m}_vs_tool_cal_ci"] = "%.3f–%.3f" % tuple(np.percentile(dlt, [2.5, 97.5])) if len(dlt) else ""
                rows.append(r)
            # đường cong để vẽ / đọc (nửa kiểm tra)
            F = D.d["feat"]
            for a, k in list(arms.items()) + [("real", None)]:
                src_fr, src_w, kk = (fog1, [1] * len(fog1), ("real", 0, 0)) if k is None else (cl1, w1, k)
                g = gcurve([(F[f][kk][2], w) for f, w in zip(src_fr, src_w)])
                o, n = ocurve([(F[f][kk][1], w) for f, w in zip(src_fr, src_w)])
                h = hcurve([(F[f][kk][0], w) for f, w in zip(src_fr, src_w)])
                curves.append({"sensor": sensor, "arm": "TEST_" + a, "param": "" if k is None else k[1],
                               "rho_min": "" if k is None else k[2],
                               **{f"G_{GBINS[i]:g}-{GBINS[i + 1]:g}": round(float(g[i]), 3) for i in range(len(g))},
                               **{f"O_{b}": round(float(o[i]), 1) for i, b in enumerate(("0-10", "10-20", "20-30", "30-50"))},
                               **{f"O_n_{b}": int(n[i]) for i, b in enumerate(("0-10", "10-20", "20-30", "30-50"))},
                               **{f"H_{fogval.BINS[i]:g}-{fogval.BINS[i + 1]:g}": round(float(h[i]), 1) for i in range(len(h))}})
            print(sensor, {a: tuple(round(x, 3) for x in point[a]) for a in arms}, {a: arms[a] for a in arms}, flush=True)

    def write(name, rs):
        ks = list(dict.fromkeys(k for r in rs for k in r))
        with open(out / name, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, ks)
            w.writeheader()
            w.writerows(rs)

    write("11_fit_params.csv", fits)
    write("12_test_summary.csv", rows)
    write("13_curves.csv", curves)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["measure", "report"])
    ap.add_argument("--sensor", choices=["hdl64", "vlp32"])
    ap.add_argument("--out")
    ap.add_argument("--feat", default="D:/stf/feat")
    ap.add_argument("--procs", type=int, default=4)
    ap.add_argument("--nb", type=int, default=1000)
    a = ap.parse_args()
    measure(a.sensor, a.out, a.procs) if a.cmd == "measure" else report(a.feat, a.out, a.nb)
