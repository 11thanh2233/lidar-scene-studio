"""Xuất mô hình GLB của animal_donors.SOURCES và EXTRA thành meshes/<lớp>.obj cho Studio gốc (chiếu tia LiDAR, mesh.py).

Dùng chung bộ đọc GLB của P1–P2 (trục, tỉ lệ, skin, gốc toạ độ ở tâm đáy), rồi giảm số tam giác bằng gộp đỉnh theo lưới
để phép giao tia–tam giác của mesh.cast đủ nhanh. Ghi kèm CREDITS.md (CC BY 4.0).

  python p1_p2/export_meshes.py --assets source-tool/lidar-scene-studio/data/assets --out source-tool/lidar-scene-studio/meshes
"""
import argparse
import os
from pathlib import Path

import numpy as np

# Lớp chỉ có GLB trong additional_assets.json (đều CC BY 4.0): xuất ra để Studio chiếu tia được, editor và lô cùng đặt được.
EXTRA = {"baby_standing": "Baby_Standing", "goat_warrior": "Goat_Warrior", "oak_tree": "Oak_Tree", "zombie_dog": "Zombie_Dog"}
MAX_FACES = 3000   # ponytail: gộp đỉnh theo lưới đều, mất chi tiết nhỏ (sừng, tai); đủ cho LiDAR 32–64 tia


def decimate(V, F, max_faces=MAX_FACES):
    """Gộp đỉnh theo ô lưới, bước ô tăng dần tới khi còn <= max_faces mặt; bỏ mặt suy biến và mặt trùng."""
    if len(F) <= max_faces:
        return V, F
    step = np.ptp(V, axis=0).max() / 200
    while True:
        _, idx, inv = np.unique(np.floor(V / step).astype(np.int64), axis=0, return_index=True, return_inverse=True)
        f = inv.reshape(-1)[F]
        f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])]
        f = f[np.unique(np.sort(f, axis=1), axis=0, return_index=True)[1]]
        if len(f) <= max_faces:
            used, f = np.unique(f, return_inverse=True)
            V2 = np.array([V[inv.reshape(-1) == u].mean(axis=0) for u in used])
            return V2, f.reshape(-1, 3)
        step *= 1.25


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--assets", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    os.environ["P1P2_ASSETS"] = str(a.assets.resolve())
    from additional_donors import additional_asset
    from animal_donors import SOURCES, animal_asset
    a.out.mkdir(parents=True, exist_ok=True)
    credits = ["# Mô hình 3D (CC BY 4.0)\n", "Các file .obj ở đây là lưới tam giác đã giảm chi tiết, xuất từ GLB gốc bằng "
               "`p1_p2/export_meshes.py`.\n", "| Lớp | Mô hình | Tác giả | Nguồn |", "|---|---|---|---|"]
    for label, asset in [(l, animal_asset(l)) for l in SOURCES] + [(l, additional_asset(l, n)) for l, n in EXTRA.items()]:
        starts = np.cumsum([0] + [len(p["v"]) for p in asset.parts[:-1]])
        V, F = decimate(np.concatenate([p["v"] for p in asset.parts]), np.concatenate([p["f"] + o for p, o in zip(asset.parts, starts)]))
        V = V - [(V[:, 0].min() + V[:, 0].max()) / 2, (V[:, 1].min() + V[:, 1].max()) / 2, V[:, 2].min()]
        src = asset.provenance.get("source", "")
        lines = [f"# {label}: {asset.name}, {asset.provenance.get('author', '')}, {src}, CC BY 4.0"]
        lines += [f"v {x:.4f} {y:.4f} {z:.4f}" for x, y, z in V] + [f"f {i + 1} {j + 1} {k + 1}" for i, j, k in F]
        (a.out / f"{label}.obj").write_text("\n".join(lines) + "\n")
        credits.append(f"| {label} | {asset.name} | {asset.provenance.get('author_display', '')} | {src} |")
        print(f"{label:12} {len(V):5d} đỉnh {len(F):5d} mặt  {np.round(np.ptp(V, axis=0), 2)} m")
    (a.out / "CREDITS.md").write_text("\n".join(credits) + "\n")


if __name__ == "__main__":
    main()
