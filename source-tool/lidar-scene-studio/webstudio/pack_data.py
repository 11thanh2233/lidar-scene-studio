"""pack_data.py — chép bộ dữ liệu có sẵn trên máy vào webstudio/dist/data để bản web phục vụ (sau lớp mật khẩu của gate.js).

Chỉ chép file mà json trỏ tới (lidar, lidarseg, ảnh camera) và map expansion; đường dẫn trong json đổi thành /nusc/<đường dẫn
tương đối>. engine.js đọc data/manifest.json, tạo file "lười" trong Pyodide: chỉ tải file nào app.py thật sự mở.
    python -X utf8 webstudio/pack_data.py [tên bộ dữ liệu ...]   (mặc định: nusc)
"""
import json
import os
import shutil
import sys
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1]
OUT = TOOL / "webstudio" / "dist" / "data"
MOUNT = "/nusc"


def pack(name: str, files: dict) -> None:
    ds = json.loads((TOOL / "data" / f"{name}.json").read_text(encoding="utf-8"))
    root = Path(ds["map_root"]).parent if ds.get("map_root") else None

    def move(p: str) -> str:
        src = Path(p)
        rel = src.relative_to(root).as_posix() if root and src.is_relative_to(root) else None
        if rel is None:
            raise SystemExit(f"{p} không nằm trong {root}")
        files[rel] = src
        return f"{MOUNT}/{rel}"

    def walk(o):
        if isinstance(o, dict):
            return {k: (v if k == "boxes" else walk(v)) for k, v in o.items()}
        if isinstance(o, list):
            return [walk(v) for v in o]
        return move(o) if isinstance(o, str) and os.path.isabs(o) and Path(o).is_file() else o

    ds["frames"] = walk(ds["frames"])
    if root:
        for m in (Path(ds["map_root"]) / "expansion").glob("*.json"):
            files[m.relative_to(root).as_posix()] = m
        ds["map_root"] = f"{MOUNT}/{Path(ds['map_root']).relative_to(root).as_posix()}"
    (OUT / f"{name}.json").write_text(json.dumps(ds, ensure_ascii=False), encoding="utf-8")


def main(names):
    OUT.mkdir(parents=True, exist_ok=True)
    files: dict = {}
    for n in names:
        pack(n, files)
    for rel, src in files.items():
        dst = OUT / "nusc" / rel
        if not (dst.is_file() and dst.stat().st_size == src.stat().st_size):
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
    manifest = {"mount": MOUNT, "datasets": [f"{n}.json" for n in names],
                "files": sorted([rel, src.stat().st_size] for rel, src in files.items())}
    (OUT / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    print(f"data: {len(names)} bộ, {len(files)} file, {sum(s.stat().st_size for s in files.values()) >> 20} MB")


if __name__ == "__main__":
    main(sys.argv[1:] or ["nusc"])
