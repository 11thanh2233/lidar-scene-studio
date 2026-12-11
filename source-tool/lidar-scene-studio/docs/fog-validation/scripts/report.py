"""report.py — khớp tham số trên nửa khớp, chấm trên nửa kiểm tra, bootstrap theo chuỗi ghi, ghi bảng CSV và hình.

  python -X utf8 report.py --feat D:/stf/feat --out ../data
Tiêu chí: ../00_TIEU_CHI.md (K1–K5), điều chỉnh: ../01_DIEU_CHINH.md.
"""
from __future__ import annotations

import argparse
import csv
import pickle
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stf  # noqa: E402

NB = 2000
EPS = 0.5


class Set:
    """Đặc trưng của một tập frame cho một nhánh: hist (F×12) và vật từng frame (nhóm, khoảng cách, số điểm)."""

    def __init__(self, feat=None, fids=(), key=None):
        self.fids = list(fids)
        self.H = np.array([feat[f][key][0] for f in self.fids], float).reshape(-1, 12)
        self.objs = [feat[f][key][1] for f in self.fids]
        self.seq = np.array([stf.seq(f) for f in self.fids])
        self._O = None

    @property
    def O(self):
        if self._O is None:
            self._O = np.vstack(self.objs) if self.objs else np.zeros((0, 3))
        return self._O

    def take(self, idx):
        s = object.__new__(Set)
        s.fids, s.H, s.seq, s._O = None, self.H[idx], self.seq[idx], None
        s.objs = [self.objs[i] for i in idx]
        return s


def curve(s):
    return s.H.mean(0)


def m1(a, b):
    return float(np.mean(np.abs(np.log((curve(a) + EPS) / (curve(b) + EPS)))))


def obj_table(s, obj_bins):
    """Trung bình số điểm trong hộp theo (nhóm, khoảng cách) và số vật."""
    out = {}
    for g in (0, 1):
        for k in range(len(obj_bins) - 1):
            m = (s.O[:, 0] == g) & (s.O[:, 1] >= obj_bins[k]) & (s.O[:, 1] < obj_bins[k + 1])
            out[(g, k)] = (s.O[m, 2].mean() if m.any() else np.nan, int(m.sum()))
    return out


def m2(a, b, obj_bins, cells=None):
    ta, tb = obj_table(a, obj_bins), obj_table(b, obj_bins)
    cells = cells or [c for c in ta if ta[c][1] >= 20 and tb[c][1] >= 20]
    v = [abs(np.log((ta[c][0] + EPS) / (tb[c][0] + EPS))) for c in cells if ta[c][1] and tb[c][1]]
    return float(np.mean(v)) if v else np.nan, cells


def near(s):
    return float(s.H[:, :2].sum(1).mean())


def boot_idx(s, rng):
    """Lấy mẫu lại theo chuỗi ghi."""
    u = np.unique(s.seq)
    pick = rng.choice(u, len(u))
    by = {q: np.flatnonzero(s.seq == q) for q in u}
    return np.concatenate([by[q] for q in pick])


def ci(x):
    x = np.asarray(x)
    x = x[np.isfinite(x)]
    return (float(np.percentile(x, 2.5)), float(np.percentile(x, 97.5))) if len(x) else (np.nan, np.nan)


def load(path):
    d = pickle.load(open(path, "rb"))
    return d


def sets_of(d, cond, half, key=("real", 0)):
    f = [x for x in d["sets"][cond] if stf.half(x) == half and x in d["feat"][cond]]
    return Set(d["feat"][cond], f, key)


def fit(d, real, clear_cond, half):
    """Tham số khớp nhất trên một nửa: tool/tool_att/stf theo M1; naive theo tổng số điểm (chốt trước) và theo M1."""
    out = {}
    for var in ("tool", "tool_att", "stf"):
        sc = {p: m1(sets_of(d, clear_cond, half, (var, p)), real) for p in d["grid"][var]}
        out[var] = min(sc, key=sc.get)
        out[var + "_curve"] = sc
    tot = real.H.sum(1).mean()
    sc = {p: abs(np.log(sets_of(d, clear_cond, half, ("naive", p)).H.sum(1).mean() / tot)) for p in d["grid"]["naive"]}
    out["naive"] = min(sc, key=sc.get)
    scm = {p: m1(sets_of(d, clear_cond, half, ("naive", p)), real) for p in d["grid"]["naive"]}
    out["naive_m1"] = min(scm, key=scm.get)
    return out


def fit_boot(d, cond, clear_cond, n, rng):
    """Phân bố V khớp (tool) khi lấy mẫu lại chuỗi ghi của nửa khớp."""
    real = sets_of(d, cond, 0)
    clears = {p: sets_of(d, clear_cond, 0, ("tool", p)) for p in d["grid"]["tool"]}
    out = []
    for _ in range(n):
        r = real.take(boot_idx(real, rng))
        ic = boot_idx(clears[d["grid"]["tool"][0]], rng)
        sc = {p: m1(c.take(ic), r) for p, c in clears.items()}
        out.append(min(sc, key=sc.get))
    return np.array(out, float)


def evaluate(d, cond, clear_cond, prm, rng, nb=NB):
    real = sets_of(d, cond, 1)
    arms = {"none": ("real", 0), "naive": ("naive", prm["naive"]), "naive_m1": ("naive", prm["naive_m1"]),
            "tool": ("tool", prm["tool"]), "tool_att": ("tool_att", prm["tool_att"]), "stf": ("stf", prm["stf"])}
    S = {a: sets_of(d, clear_cond, 1, k) for a, k in arms.items()}
    cells = m2(S["none"], real, d["obj_bins"])[1]
    point = {a: (m1(s, real), m2(s, real, d["obj_bins"], cells)[0], near(s)) for a, s in S.items()}
    point["real"] = (0.0, 0.0, near(real))
    bs = defaultdict(list)
    for _ in range(nb):
        r = real.take(boot_idx(real, rng))
        ic = boot_idx(S["none"], rng)
        v = {a: (m1(s.take(ic), r), m2(s.take(ic), r, d["obj_bins"], cells)[0]) for a, s in S.items()}
        for a in v:
            bs[a + "_m1"].append(v[a][0])
            bs[a + "_m2"].append(v[a][1])
        for a in ("none", "naive", "naive_m1", "tool_att", "stf"):
            bs["d_m1_" + a].append(v[a][0] - v["tool"][0])
            bs["d_m2_" + a].append(v[a][1] - v["tool"][1])
        bs["near_ratio"].append(near(S["tool"].take(ic)) / max(near(r), 1e-9))
    return real, S, point, {k: ci(v) for k, v in bs.items()}, cells


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--feat", default="D:/stf/feat")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "data"))
    ap.add_argument("--nb", type=int, default=NB)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(exist_ok=True)
    rng = np.random.default_rng(0)
    D = {s: load(Path(a.feat) / f"feat_{s}.pkl") for s in ("hdl64", "vlp32")}
    summary, fits, curves, objrows = [], [], [], []
    jobs = [(s, c, "clear") for s in ("hdl64", "vlp32") for c in ("dense", "light")] + [("vlp32", "dense", "clearC")]
    vboot = {}
    for s, cond, cc in jobs:
        d = D[s]
        if cc not in d["sets"]:       # bộ đêm không có clearC
            continue
        real0 = sets_of(d, cond, 0)
        prm = fit(d, real0, cc, 0)
        vb = fit_boot(d, cond, cc, 500, rng)
        vboot[(s, cond, cc)] = vb
        lo, hi = np.percentile(vb, [2.5, 97.5])
        fits.append({"sensor": s, "fog": cond, "clear_set": cc, "n_fit_real": len(real0.H),
                     "n_fit_clear": len(sets_of(d, cc, 0).H), "V_tool": prm["tool"], "V_tool_boot95": f"{lo:g}–{hi:g}",
                     "V_tool_att": prm["tool_att"], "beta_stf": prm["stf"], "p_naive_total": prm["naive"],
                     "p_naive_m1": prm["naive_m1"]})
        for var in ("tool", "tool_att", "stf"):
            for p, v in prm[var + "_curve"].items():
                curves.append({"sensor": s, "fog": cond, "clear_set": cc, "arm": var, "param": p, "M1_fit": round(v, 4)})
        real, S, point, cis, cells = evaluate(d, cond, cc, prm, rng, a.nb)
        for arm, (v1, v2, nr) in point.items():
            row = {"sensor": s, "fog": cond, "clear_set": cc, "arm": arm,
                   "param": {"tool": prm["tool"], "tool_att": prm["tool_att"], "stf": prm["stf"], "naive": prm["naive"],
                             "naive_m1": prm["naive_m1"]}.get(arm, ""),
                   "n_test_real": len(real.H), "n_test_clear": len(S["none"].H),
                   "M1": round(v1, 4), "M1_ci": "%.3f–%.3f" % cis.get(arm + "_m1", (0, 0)),
                   "M2": round(v2, 4), "M2_ci": "%.3f–%.3f" % cis.get(arm + "_m2", (0, 0)),
                   "dM1_vs_tool_ci": "%.3f–%.3f" % cis["d_m1_" + arm] if "d_m1_" + arm in cis else "",
                   "dM2_vs_tool_ci": "%.3f–%.3f" % cis["d_m2_" + arm] if "d_m2_" + arm in cis else "",
                   "near_0_5m": round(nr, 1), "pts_per_frame": round(float((S[arm] if arm in S else real).H.sum(1).mean()), 1)}
            if arm == "tool":
                row["near_ratio_ci"] = "%.2f–%.2f" % cis["near_ratio"]
            summary.append(row)
        for arm, ss in list(S.items()) + [("real", real)]:
            c = curve(ss)
            curves.append({"sensor": s, "fog": cond, "clear_set": cc, "arm": "curve_" + arm, "param": "",
                           **{f"{d['bins'][i]:g}-{d['bins'][i + 1]:g}": round(float(c[i]), 1) for i in range(len(c))}})
            for (g, k), (m, n) in obj_table(ss, d["obj_bins"]).items():
                objrows.append({"sensor": s, "fog": cond, "clear_set": cc, "arm": arm, "group": ["car", "pedestrian"][g],
                                "dist": f"{d['obj_bins'][k]:g}-{d['obj_bins'][k + 1]:g}", "mean_pts": round(float(m), 1) if n else "",
                                "n": n, "in_M2": (g, k) in cells})
        print(s, cond, cc, prm["tool"], {r["arm"]: (r["M1"], r["M2"]) for r in summary[-7:]}, flush=True)

    def write(name, rows):
        keys = list(dict.fromkeys(k for r in rows for k in r))
        with open(out / name, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, keys)
            w.writeheader()
            w.writerows(rows)

    write("01_fit_params.csv", fits)
    write("02_test_summary.csv", summary)
    write("03_curves.csv", curves)
    write("04_objects.csv", objrows)
    np.savez(out / "05_V_bootstrap.npz", **{"_".join(k): v for k, v in vboot.items()})
    verdict(fits, summary, vboot, out)


def verdict(fits, summary, vboot, out):
    g = {(r["sensor"], r["fog"], r["clear_set"], r["arm"]): r for r in summary}
    f = {(r["sensor"], r["fog"], r["clear_set"]): r for r in fits}

    def pos(s):
        lo, hi = map(float, s.split("–"))
        return lo > 0, s

    k = {}
    t = g[("hdl64", "dense", "clear", "tool")]
    k["K1"] = (t["M1"] < g[("hdl64", "dense", "clear", "naive")]["M1"] and t["M1"] < g[("hdl64", "dense", "clear", "none")]["M1"]
               and pos(g[("hdl64", "dense", "clear", "naive")]["dM1_vs_tool_ci"])[0])
    k["K2"] = all(f[(s, "dense", "clear")]["V_tool"] < f[(s, "light", "clear")]["V_tool"] for s in ("hdl64", "vlp32"))
    vh, vv = f[("hdl64", "dense", "clear")]["V_tool"], f[("vlp32", "dense", "clear")]["V_tool"]
    k["K3"] = 1 / 1.5 <= vv / vh <= 1.5
    k["K4"] = (t["M2"] < g[("hdl64", "dense", "clear", "naive")]["M2"]
               and pos(g[("hdl64", "dense", "clear", "naive")]["dM2_vs_tool_ci"])[0])
    nr = t["near_0_5m"] / g[("hdl64", "dense", "clear", "real")]["near_0_5m"]
    k["K5"] = 0.5 <= nr <= 2
    lines = ["| Tiêu chí | Kết quả | Số |", "|---|---|---|",
             f"| K1 | {'đạt' if k['K1'] else 'không đạt'} | M1 tool {t['M1']}, naive {g[('hdl64', 'dense', 'clear', 'naive')]['M1']}, none {g[('hdl64', 'dense', 'clear', 'none')]['M1']}; CI(naive−tool) {g[('hdl64', 'dense', 'clear', 'naive')]['dM1_vs_tool_ci']} |",
             f"| K2 | {'đạt' if k['K2'] else 'không đạt'} | V dày/nhẹ: HDL-64 {f[('hdl64', 'dense', 'clear')]['V_tool']}/{f[('hdl64', 'light', 'clear')]['V_tool']}, VLP-32 {f[('vlp32', 'dense', 'clear')]['V_tool']}/{f[('vlp32', 'light', 'clear')]['V_tool']} m |",
             f"| K3 | {'đạt' if k['K3'] else 'không đạt'} | V sương dày VLP-32/HDL-64 = {vv}/{vh} = {vv / vh:.2f} |",
             f"| K4 | {'đạt' if k['K4'] else 'không đạt'} | M2 tool {t['M2']}, naive {g[('hdl64', 'dense', 'clear', 'naive')]['M2']}; CI(naive−tool) {g[('hdl64', 'dense', 'clear', 'naive')]['dM2_vs_tool_ci']} |",
             f"| K5 | {'đạt' if k['K5'] else 'không đạt'} | điểm 0–5 m tool/thật = {nr:.2f} (CI {t.get('near_ratio_ci', '')}) |"]
    (out / "00_KET_LUAN_TIEU_CHI.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
