"""figures.py — vẽ 3 hình của báo cáo từ các CSV trong ../data (không cần dữ liệu STF).

  python -X utf8 figures.py
"""
import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

D = Path(__file__).resolve().parent.parent / "data"
OUT = Path(__file__).resolve().parent.parent / "img"
STYLE = {"real": ("Sương thật", "k", "-"), "none": ("Trời quang (không mô phỏng)", "0.6", "--"),
         "tool": ("Mô hình gốc (Hahner)", "C3", "-"), "tool_att": ("Mô hình gốc, bỏ backscatter", "C1", ":"),
         "naive": ("Bỏ điểm ngẫu nhiên", "C0", "-."), "stf": ("Mô hình STF", "C2", "--")}


def rows(path):
    return list(csv.DictReader(open(path, encoding="utf-8")))


def range_curves(ax, sensor):
    r = [x for x in rows(D / "prereg/03_curves.csv") if x["sensor"] == sensor and x["fog"] == "dense"
         and x["clear_set"] == "clear" and x["arm"].startswith("curve_")]
    bins = [k for k in r[0] if "-" in k and k[0].isdigit()]
    mid = [np.mean([float(v) for v in b.split("-")]) for b in bins]
    for x in r:
        arm = x["arm"][6:]
        if arm not in STYLE:
            continue
        lab, c, ls = STYLE[arm]
        ax.plot(mid, [float(x[b]) for b in bins], ls, color=c, label=lab + (f" ({x['param']})" if x["param"] else ""), lw=1.6)
    ax.set_yscale("log")
    ax.set_xlabel("Khoảng cách (m)")
    ax.set_ylabel("Số điểm trung bình mỗi frame")
    ax.set_title(f"{sensor.upper()} — sương dày, nửa kiểm tra")
    ax.grid(alpha=0.3)


def main():
    OUT.mkdir(exist_ok=True)
    fig, axs = plt.subplots(1, 2, figsize=(12, 4.5))
    for ax, s in zip(axs, ("hdl64", "vlp32")):
        range_curves(ax, s)
    axs[0].legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(OUT / "h1_duong_cong_khoang_cach.png", dpi=120)

    fig, axs = plt.subplots(1, 2, figsize=(12, 4.5))
    ob = [x for x in rows(D / "prereg/04_objects.csv") if x["fog"] == "dense" and x["clear_set"] == "clear" and x["group"] == "car"]
    dists = ["0-10", "10-20", "20-30", "30-50"]
    for ax, s in zip(axs, ("hdl64", "vlp32")):
        for i, arm in enumerate(("real", "none", "tool", "naive")):
            v = [next((float(x["mean_pts"] or "nan") for x in ob if x["sensor"] == s and x["arm"] == arm and x["dist"] == d), np.nan) for d in dists]
            ax.bar(np.arange(4) + i * 0.2 - 0.3, v, 0.2, label=STYLE[arm][0], color=STYLE[arm][1])
        ax.set_xticks(range(4), [d + " m" for d in dists])
        ax.set_yscale("log")
        ax.set_ylabel("Điểm trong hộp xe con (trung bình)")
        ax.set_title(f"{s.upper()} — xe con, sương dày, nửa kiểm tra")
    axs[0].legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(OUT / "h2_diem_tren_xe.png", dpi=120)

    fig, axs = plt.subplots(1, 2, figsize=(12, 4.5))
    sc = rows(D / "sector/23_sector_curves.csv")
    for ax, s in zip(axs, ("hdl64", "vlp32")):
        for x in sc:
            if x["sensor"] != s or x["curve"] not in ("real_fog", "clear"):
                continue
            bins = [k for k in x if "-" in k and k[0].isdigit()]
            mid = [np.mean([float(v) for v in b.split("-")]) for b in bins]
            ax.plot(mid, [float(x[b]) for b in bins], "-" if x["curve"] == "real_fog" else "--",
                    color="C3" if x["sector"] == "front" else "C0",
                    label=f"{'Phía trước ±30°' if x['sector'] == 'front' else 'Hai bên 60–150°'} — {'sương thật' if x['curve'] == 'real_fog' else 'trời quang'}")
        ax.set_yscale("log")
        ax.set_xlabel("Khoảng cách (m)")
        ax.set_ylabel("Số điểm trung bình mỗi frame")
        ax.set_title(f"{s.upper()} — theo hướng quanh xe")
        ax.grid(alpha=0.3)
    axs[1].legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(OUT / "h3_theo_huong.png", dpi=120)
    print("ghi", OUT)


if __name__ == "__main__":
    main()
