"""components.py — Thành phần bổ sung cho P1–P2 của bản cài: Blender, asset 3D, kho ảnh mẫu.

Bộ cài không đóng kèm (tổng khoảng 2,3 GB). App quét máy; thiếu thì tải về thư mục dữ liệu, kiểm SHA-256, giải nén.
Chỗ đặt mặc định trùng chỗ desktop.py tìm (<thư mục dữ liệu>/blender, /assets, /p1p2_source), nên không phải ghi cài đặt.
Asset và kho ảnh mẫu nằm ở bản phát hành DATA_TAG của repo riêng tư: cần token GitHub như khi cập nhật app.
"""
import hashlib
import os
import shutil
import sys
import threading
import urllib.request
import zipfile
from pathlib import Path

import support
from support import Oops

# Blender chính chủ, bản zip chạy không cần cài (Windows). Máy khác: tự cài từ blender.org.
BLENDER_ZIP = ("https://download.blender.org/release/Blender5.3/blender-5.3.1-windows-x64.zip",
               "7545c1e6e505297e8ba63d2cd6939daeba6c90c91946a8f6b7ef741e334b8005", 425321584)
DATA_TAG = "p1p2-data-v1"
DATA = {   # tên thành phần: [(file, sha256, byte)], giải nén chồng vào cùng một thư mục
    "assets": [("p1p2-assets-1.zip", "84b45d7bb8cd3fdee109710d2ff3c93b2447963327fcb1e9db856af898286d12", 1486649202),
               ("p1p2-assets-2.zip", "9546b6a7a3bf531c2fc2af27ba7ab5bc6304e14426a87b7ecb739a68312a01bd", 373906105)],
    "bank": [("p1p2-source-bank.zip", "d1c63741b2629fb9f2bcbdf1784fe7dec4e4f6edbde58d558561676a0a3a8c29", 14217166)],
}
JOBS = {}   # tên -> {busy, done, total, stage, stage_en, error, error_en, ok}


def blender_exe(setting: str, home: Path) -> Path | None:
    """Blender cho P1–P2: file hay thư mục trong Cài đặt; để trống thì tìm bản đã tải, PATH, chỗ cài mặc định."""
    if setting:
        tries = [Path(setting)]
    else:
        which = shutil.which("blender")
        tries = sorted((home / "blender").glob("blender-*"), reverse=True) + ([Path(which)] if which else []) + sorted(
            Path(os.environ.get("ProgramFiles", "C:/Program Files")).glob("Blender Foundation/Blender*"), reverse=True) + [Path("/Applications/Blender.app")]
    for p in tries:
        for f in (p, p / "blender.exe", p / "blender", p / "Contents/MacOS/Blender"):
            if f.is_file():
                return f
    return None


def assets_dir(setting: str, home: Path) -> Path:
    return Path(setting or os.environ.get("P1P2_ASSETS") or home / "assets")


def scan(settings: dict, home: Path) -> dict:
    """Máy đang có gì; giao diện hiện kèm tiến độ tải (JOBS)."""
    b = blender_exe(settings.get("blender", ""), home)
    a = assets_dir(settings.get("assets", ""), home)
    return {"blender": {"ok": bool(b), "path": str(b or ""), "size": BLENDER_ZIP[2], "auto": sys.platform == "win32"},
            "assets": {"ok": (a / "truck").is_dir(), "path": str(a), "size": sum(s for *_, s in DATA["assets"]), "auto": True},
            "bank": {"ok": (home / "p1p2_source" / "generation.json").is_file(), "path": str(home / "p1p2_source"),
                     "size": sum(s for *_, s in DATA["bank"]), "auto": True},
            "token": bool(settings.get("gh_token")), "jobs": JOBS}


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _fetch(r, dest: Path, sha: str, job: dict):
    """Ghi luồng tải vào dest, cộng tiến độ, kiểm SHA-256; sai thì xoá file."""
    h, part = hashlib.sha256(), dest.with_suffix(".part")
    with r, part.open("wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
            h.update(chunk)
            job["done"] += len(chunk)
    if h.hexdigest() != sha:
        part.unlink()
        raise Oops(f"File {dest.name} tải về bị hỏng (sai mã kiểm tra). Bấm tải lại.", f"{dest.name} is corrupt (SHA-256 mismatch).")
    part.replace(dest)


def _release_assets(token: str) -> dict:
    import json
    with support.github(f"/repos/{support.REPO}/releases/tags/{DATA_TAG}", token) as r:
        return {a["name"]: a["id"] for a in json.loads(r.read()).get("assets", [])}


def install(name: str, token: str, home: Path) -> dict:
    """Tải và giải nén một thành phần ở luồng nền; giao diện hỏi lại scan() để lấy tiến độ."""
    if name not in ("blender", *DATA):
        raise KeyError(name)
    job = JOBS.get(name)
    if job and job["busy"]:
        return job
    if name != "blender" and not token:
        raise Oops("Cần token GitHub (quyền đọc repo của nhóm) để tải. Dán token ở Cài đặt > Cập nhật.",
                   "A GitHub token (read access to the team repo) is needed. Paste it in Settings > Updates.")
    if name == "blender" and sys.platform != "win32":
        raise Oops("Trên máy này hãy tự cài Blender từ blender.org.", "Install Blender from blender.org on this computer.")
    files = [(Path(BLENDER_ZIP[0]).name, BLENDER_ZIP[1], BLENDER_ZIP[2])] if name == "blender" else DATA[name]
    job = JOBS[name] = {"busy": True, "done": 0, "total": sum(s for *_, s in files), "stage": "Đang tải", "stage_en": "Downloading",
                        "error": "", "error_en": "", "ok": False}
    target = {"blender": home / "blender", "assets": home / "assets", "bank": home / "p1p2_source"}[name]

    def work():
        down = home / "downloads"
        try:
            down.mkdir(parents=True, exist_ok=True)
            ids = {} if name == "blender" else _release_assets(token)
            for fname, sha, size in files:
                dest = down / fname
                if dest.is_file() and dest.stat().st_size == size and _sha(dest) == sha:
                    job["done"] += size   # đã tải đủ ở lần trước (lỗi lúc giải nén)
                    continue
                if name == "blender":
                    r = urllib.request.urlopen(urllib.request.Request(BLENDER_ZIP[0], headers={"User-Agent": "LiDAR-Scene-Studio"}), timeout=60)
                else:
                    if fname not in ids:
                        raise Oops(f"Bản phát hành {DATA_TAG} thiếu file {fname}.", f"Release {DATA_TAG} has no {fname}.")
                    r = support.github(f"/repos/{support.REPO}/releases/assets/{ids[fname]}", token, "application/octet-stream", 60)
                    if getattr(r, "code", 200) in (301, 302, 303, 307, 308):
                        r = urllib.request.urlopen(urllib.request.Request(r.headers["Location"], headers={"User-Agent": "LiDAR-Scene-Studio"}), timeout=60)
                _fetch(r, dest, sha, job)
            job.update(stage="Đang giải nén", stage_en="Extracting")
            target.mkdir(parents=True, exist_ok=True)
            for fname, *_ in files:
                with zipfile.ZipFile(down / fname) as z:
                    z.extractall(target)
                (down / fname).unlink()
            job["ok"] = True
        except Oops as e:
            job.update(error=str(e), error_en=e.en)
            support.log_error("server", f"components.{name}", e.en, level="user")
        except Exception as e:
            job.update(error=f"Tải {name} bị lỗi: {e}", error_en=f"{name} install failed: {type(e).__name__}: {e}")
            support.log_exception("server", f"components.{name}", e)
        finally:
            job.update(busy=False, stage="", stage_en="")
    threading.Thread(target=work, daemon=True).start()
    return job
