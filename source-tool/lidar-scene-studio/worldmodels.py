"""worldmodels.py — nén model GLB của kho asset (40–400 MB mỗi file) thành bản nhẹ cho màn "Cảnh 3D" của Studio.

Dùng gltf-transform (mã nguồn mở, cần Node): giảm lưới bằng meshoptimizer, texture về tối đa 1024 px dạng WebP, nén Meshopt.
Ra data/worldmodels/<lớp>/<tên>.glb và data/worldmodels/index.json = {lớp: [{name, file, axis, scale}]}.
scale = kích thước thật / kích thước gốc của GLB (bảng SOURCES của P1–P2, cho con vật và đồ vật chèn); None = co theo hộp nhãn.
axis = hướng đầu xe trong hệ gốc của GLB (lấy từ bảng VEHICLE_PRESETS của P1–P2, đã duyệt tay); None = chưa ai duyệt,
màn 3D tự lấy trục dài nhất làm chiều dài nên đầu và đuôi có thể ngược.

Xe mình (ego): --ego trỏ tới model VF7 cam của project xe bay (flycarvanhdaibar/model/vf7.glb: thân + 1 bánh mẫu, đầu xe hướng -z,
gốc toạ độ ở tâm trục bánh). Chỉ đổi nén Draco sang Meshopt, giữ nguyên hai nút Body và Wheel; màn 3D nhân bánh mẫu ra 4 theo "wheels".

  python3 -I worldmodels.py --assets data/assets --presets ../../p1_p2/phase2c_asset.py --tool "npx -y @gltf-transform/cli@4"
"""
from __future__ import annotations

import argparse
import json
import shlex
import struct
import subprocess
from pathlib import Path

UNREVIEWED = ("truck",)   # lớp chưa có trong VEHICLE_PRESETS: lấy mọi model, axis = None
SKIP = {"Skylar_Breeze_Summer_Character"}   # đồ đi biển: lạc lõng giữa cảnh đường phố


def presets(path: Path) -> dict:
    """Bảng {tên: (lớp, hướng đầu, ...)} đọc từ mã P1–P2 mà không import nó (nó kéo theo cả bộ dựng ảnh)."""
    src = path.read_text(encoding="utf-8")
    i = src.index("VEHICLE_PRESETS = {")
    return eval(src[i + len("VEHICLE_PRESETS = "):src.index("\n}\n", i) + 2], {"__builtins__": {}})   # file của chính repo này, chỉ là một dict hằng


def sources(path: Path) -> dict:
    """Bảng {lớp: (tên, file, hướng đầu, tỉ lệ, ...)} của con vật và đồ vật chèn, cũng đọc từ mã P1–P2."""
    src = path.read_text(encoding="utf-8")
    i = src.index("SOURCES = {")
    return eval(src[i + len("SOURCES = "):src.index("\n}\n", i) + 2], {"__builtins__": {}})   # như trên: một dict hằng của chính repo này


def spec_gloss(glb: Path) -> bool:
    """GLB dùng vật liệu specular-glossiness (three.js không còn đọc): phải đổi sang metal-rough trước."""
    b = glb.read_bytes()[:20 + 8_000_000]
    return b"KHR_materials_pbrSpecularGlossiness" in b[20:20 + struct.unpack("<I", b[12:16])[0]]


FOLDERS = {"goat": ("goat", "groat")}   # thư mục asset có máy viết "groat"


def find_glb(assets: Path, label: str, name: str) -> Path | None:
    for d in (assets / f / sub / name for f in FOLDERS.get(label, (label,)) for sub in ("candidates", "")):
        if d.is_dir() and (g := sorted(d.glob("*.glb"))):
            return g[0]
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    here = Path(__file__).resolve().parent
    ap.add_argument("--assets", type=Path, default=here / "data" / "assets")
    ap.add_argument("--presets", type=Path, default=here.parent.parent / "p1_p2" / "phase2c_asset.py")
    ap.add_argument("--out", type=Path, default=here / "data" / "worldmodels")
    ap.add_argument("--tool", default="npx -y @gltf-transform/cli@4", help="lệnh chạy gltf-transform")
    ap.add_argument("--max-mb", type=float, default=140, help="bỏ qua GLB gốc lớn hơn mức này (Node hết bộ nhớ)")
    ap.add_argument("--ego", type=Path, help="model xe mình (vf7.glb của project xe bay); bỏ trống thì giữ bản đã nén lần trước")
    a = ap.parse_args()
    jobs = [(v[0], name, list(v[1]), None) for name, v in presets(a.presets).items()]
    for label in UNREVIEWED:
        jobs += [(label, d.name, None, None) for d in sorted((a.assets / label / "candidates").glob("*")) if d.is_dir()]
    jobs += [(label, v[0], list(v[2]), v[3]) for label, v in sources(a.presets.with_name("animal_donors.py")).items()]
    jobs.append(("pedestrian_child", "Baby_Standing", None, None))
    index, ego = {}, a.out / "ego" / "VF7.glb"
    if a.ego:
        ego.parent.mkdir(parents=True, exist_ok=True)
        r = subprocess.run([*shlex.split(a.tool), "meshopt", str(a.ego), str(ego)], capture_output=True, text=True)
        print(f"ego/VF7: {(r.stderr or r.stdout).strip()[-120:]}" if r.returncode else f"ego/VF7: {ego.stat().st_size / 1e6:.2f} MB", flush=True)
    if ego.exists():
        index["ego"] = [{"name": "VF7", "file": "ego/VF7.glb", "axis": [0, 0, -1], "scale": 1, "wheels": [0.81, 1.425, 0.375]}]   # wheels: nửa vết bánh, nửa chiều dài cơ sở, bán kính bánh (m); gốc của Body ở mặt đất nên tâm bánh cao đúng bằng bán kính
    for label, name, axis, scale in jobs:
        if name in SKIP:
            continue
        src, dst = find_glb(a.assets, "baby_standing" if label == "pedestrian_child" else label, name), a.out / label / f"{name}.glb"
        if src is None or src.stat().st_size > a.max_mb * 1e6:
            print(f"bỏ qua {label}/{name}: " + ("không thấy file" if src is None else f"{src.stat().st_size / 1e6:.0f} MB"), flush=True)
            continue
        if not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp, use = dst.with_suffix(".tmp.glb"), src
            if spec_gloss(src):
                use = dst.with_suffix(".mr.glb")
                subprocess.run([*shlex.split(a.tool), "metalrough", str(src), str(use)], capture_output=True, text=True)
            r = subprocess.run([*shlex.split(a.tool), "optimize", str(use), str(tmp), "--compress", "meshopt", "--texture-compress", "webp",
                                "--texture-size", "1024", "--simplify-error", "0.002", "--palette", "false"], capture_output=True, text=True)
            dst.with_suffix(".mr.glb").unlink(missing_ok=True)
            if r.returncode or not tmp.exists():
                print(f"lỗi {label}/{name}: {(r.stderr or r.stdout).strip()[-200:]}", flush=True)
                tmp.unlink(missing_ok=True)
                continue
            tmp.replace(dst)
        print(f"{label}/{name}: {src.stat().st_size / 1e6:.0f} MB -> {dst.stat().st_size / 1e6:.2f} MB", flush=True)
        index.setdefault(label, []).append({"name": name, "file": f"{label}/{name}.glb", "axis": axis, "scale": scale})
        (a.out / "index.json").write_text(json.dumps(index, indent=1), encoding="utf-8")   # ghi dần: dừng giữa chừng vẫn dùng được phần đã xong


if __name__ == "__main__":
    main()
