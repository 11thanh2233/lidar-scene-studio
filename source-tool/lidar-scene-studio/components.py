"""components.py — Thành phần bổ sung, bộ cài không đóng kèm: Blender, asset 3D, kho ảnh mẫu (P1–P2), bộ dữ liệu đầu vào, model của màn "Cảnh 3D".

App quét máy; thiếu thì tải về thư mục dữ liệu, kiểm SHA-256, giải nén.
Chỗ đặt mặc định trùng chỗ desktop.py tìm (<thư mục dữ liệu>/blender, /assets, /p1p2_source), nên không phải ghi cài đặt.
Asset 3D và bộ dữ liệu đầu vào nằm ở Google Drive của nhóm (DRIVE; ai có link đều tải được, gói do desktop/pack_data.py dựng).
Kho ảnh mẫu nằm ở bản phát hành DATA_TAG của repo riêng tư: cần token GitHub như khi cập nhật app.
nuScenes và mọi thứ cắt ra từ nó là CC BY-NC-SA 4.0: chỉ dùng trong nhóm, phi thương mại.
"""
import hashlib
import os
import shutil
import sys
import threading
import urllib.error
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
    "assets": [("lss-assets-v1.zip", "d1ccb832239dbe99942f1c5f4a1edea07c42dc65aea53b40e5c08deabc16ab5c", 3835257121)],
    "bank": [("p1p2-source-bank.zip", "d1c63741b2629fb9f2bcbdf1784fe7dec4e4f6edbde58d558561676a0a3a8c29", 14217166)],
    "datasets": [("lss-datasets-mini-v1.zip", "cc7be4e6cdeca643d2206f7099d60157a1c67336c5337b10b9f85d67f61913b2", 621435604),
                 ("lss-datasets-trainval06-v1.zip", "5890c8c56c9eae9d5fc4d920b289afb994aee7c49fd313bcc586a57da50dc007", 1365035176)],
    # model nhẹ của màn "Cảnh 3D" (worldmodels.py), 6 gói dưới 7 MB vì connector Drive không nhận file lớn hơn (desktop/pack_data.py worldmodels --part=i/6)
    "worldmodels": [
        ("lss-worldmodels-v1-1.zip", "e8b824da4456123193584f9f29abe92a0d3a24ed54e4ea8498ff3bd4e8deef3a", 6747773),
        ("lss-worldmodels-v1-2.zip", "36d87705e46197bf74c48200a72e3bc16f7071a560e745d0559b063a95ea9a1e", 6113558),
        ("lss-worldmodels-v1-3.zip", "ad55ca3901ca220b1c59d9a1f5d2f23561cd1945f01aa328143e99d8422d4b47", 5204355),
        ("lss-worldmodels-v1-4.zip", "cc3a2dcc64e17b4201bc58d9d55f69bdb954472ad07702758e598f42b4cf1382", 5009591),
        ("lss-worldmodels-v1-5.zip", "a389d52482170f7330379792cb8cc11f110739975a05b55a62ab0410a0b801d5", 4463257),
        ("lss-worldmodels-v1-6.zip", "5acbea0143b0895dab7041c89aa55cd5fea3853b20e376703bfa5606a7f03acc", 4860009),
    ],
}
DRIVE = {   # file nằm ở Google Drive: tên -> id. File không có ở đây thì lấy từ bản phát hành DATA_TAG trên GitHub.
    "lss-assets-v1.zip": "1Rc2M2l8pt9ttYwZVEc_f25kfhnoNhDMo",
    "lss-datasets-mini-v1.zip": "1IGNICxirBabmiHbWHBPWeET1zhbabSaG",
    "lss-datasets-trainval06-v1.zip": "1M6ugbekUTLpNDRe7kKOLVJeORTiJ5Q7W",
    "lss-worldmodels-v1-1.zip": "1z6PozlW85JVMH9nWDLdSO_O-VI4xTVe9",
    "lss-worldmodels-v1-2.zip": "18yZW8oJFe_UWZPQHyAhCJXM5eU3PWrnZ",
    "lss-worldmodels-v1-3.zip": "1QOzdXwAvcYVsvQ_IpkC1AY92Z__fNWuE",
    "lss-worldmodels-v1-4.zip": "1ZMdljkgAP6-JaL0pW3_Qa_Ky5h4VsKFR",
    "lss-worldmodels-v1-5.zip": "1jD_rMResJnOUf4bWAeCBLB5n3Xe90-H2",
    "lss-worldmodels-v1-6.zip": "1F0C4wPMOsoKR9QOEtz76ZUGeyruBzZBt",
}
DATASETS_MARK = "sources/.lss-datasets-v1"   # ghi sau khi giải nén xong gói bộ dữ liệu
SETS = ("nusc", "nusc_plus", "nusc_tv06", "nusc_tv06_extra", "nusc_tv06_map", "rare_test", "rare_train")   # các bộ trong hai gói (desktop/pack_data.py SETS)
UA = {"User-Agent": "LiDAR-Scene-Studio"}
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
    have = [n for n in SETS if (home / "data" / f"{n}.json").is_file()]   # bộ đã có trên máy dù không tải qua app (thêm tay, máy cũ)
    return {"blender": {"ok": bool(b), "path": str(b or ""), "size": BLENDER_ZIP[2], "auto": sys.platform == "win32"},
            "assets": {"ok": (a / "truck").is_dir(), "path": str(a), "size": sum(s for *_, s in DATA["assets"]), "auto": True},
            "bank": {"ok": (home / "p1p2_source" / "generation.json").is_file(), "path": str(home / "p1p2_source"),
                     "size": sum(s for *_, s in DATA["bank"]), "auto": True},
            "datasets": {"ok": (home / "data" / DATASETS_MARK).is_file() or len(have) == len(SETS), "path": str(home / "data"),
                         "size": sum(s for *_, s in DATA["datasets"]), "auto": True, "have": have, "of": len(SETS)},
            "worldmodels": {"ok": (home / "data" / "worldmodels" / "index.json").is_file(), "path": str(home / "data" / "worldmodels"),
                            "size": sum(s for *_, s in DATA["worldmodels"]), "auto": True},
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


def _drive(fname: str):
    """Mở luồng tải một file Google Drive chia sẻ theo link. Drive trả trang HTML khi file bị khoá hoặc hết hạn mức tải."""
    link = f"https://drive.google.com/file/d/{DRIVE[fname]}/view"
    try:
        r = urllib.request.urlopen(urllib.request.Request(f"https://drive.usercontent.google.com/download?id={DRIVE[fname]}&export=download&confirm=t", headers=UA), timeout=60)
    except urllib.error.HTTPError as e:
        r = e
    if getattr(r, "code", 200) != 200 or "text/html" in r.headers.get("Content-Type", ""):
        raise Oops(f"Google Drive không cho tải tự động {fname} (file bị khoá hoặc hết hạn mức tải trong ngày). Tải bằng trình duyệt ở {link}, "
                   "chép file vào thư mục downloads trong thư mục dữ liệu, rồi bấm tải lại.",
                   f"Google Drive refused the automatic download of {fname} (not shared, or over its daily quota). Download it in a browser from {link}, "
                   "put the file in the downloads folder inside the data folder, then start the download again.")
    return r


def _unpack_datasets(z: zipfile.ZipFile, data: Path) -> list[str]:
    """Giải nén một gói bộ dữ liệu vào thư mục data: file nguồn vào sources/, json ở gốc với @SRC@ đổi thành đường dẫn thật.
    Bộ dữ liệu trùng tên đã có trên máy thì giữ nguyên (không ghi đè dữ liệu của người dùng); trả tên các bộ đó."""
    src, kept = (data / "sources").resolve().as_posix().encode("utf-8"), []
    for m in z.infolist():
        if m.is_dir():
            continue
        dest = data / m.filename
        if "/" in m.filename:
            if not (dest.is_file() and dest.stat().st_size == m.file_size):
                z.extract(m, data)
        elif dest.exists():
            kept.append(m.filename)
        else:
            dest.write_bytes(z.read(m).replace(b"@SRC@", src))
    return kept


def install(name: str, token: str, home: Path) -> dict:
    """Tải và giải nén một thành phần ở luồng nền; giao diện hỏi lại scan() để lấy tiến độ."""
    if name not in ("blender", *DATA):
        raise KeyError(name)
    job = JOBS.get(name)
    if job and job["busy"]:
        return job
    files = [(Path(BLENDER_ZIP[0]).name, BLENDER_ZIP[1], BLENDER_ZIP[2])] if name == "blender" else DATA[name]
    github = name != "blender" and any(f not in DRIVE for f, *_ in files)
    if github and not token:
        raise Oops("Cần token GitHub (quyền đọc repo của nhóm) để tải. Dán token ở Cài đặt > Cập nhật.",
                   "A GitHub token (read access to the team repo) is needed. Paste it in Settings > Updates.")
    if name == "blender" and sys.platform != "win32":
        raise Oops("Trên máy này hãy tự cài Blender từ blender.org.", "Install Blender from blender.org on this computer.")
    total = sum(s for *_, s in files)
    home.mkdir(parents=True, exist_ok=True)
    free, need = shutil.disk_usage(home).free, int(total * 2.4)   # file zip cộng phần giải nén
    if free < need:
        raise Oops(f"Ổ đĩa chứa {home} còn {free / 1e9:.1f} GB trống; cần khoảng {need / 1e9:.1f} GB để tải và giải nén.",
                   f"The disk holding {home} has {free / 1e9:.1f} GB free; about {need / 1e9:.1f} GB is needed to download and unpack.")
    job = JOBS[name] = {"busy": True, "done": 0, "total": total, "stage": "Đang tải", "stage_en": "Downloading",
                        "error": "", "error_en": "", "ok": False, "kept": []}
    target = {"blender": home / "blender", "assets": home / "assets", "bank": home / "p1p2_source", "datasets": home / "data",
              "worldmodels": home / "data" / "worldmodels"}[name]

    def work():
        down = home / "downloads"
        try:
            down.mkdir(parents=True, exist_ok=True)
            ids = _release_assets(token) if github else {}
            for fname, sha, size in files:
                dest = down / fname
                if dest.is_file() and dest.stat().st_size == size and _sha(dest) == sha:
                    job["done"] += size   # đã tải đủ ở lần trước (lỗi lúc giải nén)
                    continue
                if name == "blender":
                    r = urllib.request.urlopen(urllib.request.Request(BLENDER_ZIP[0], headers=UA), timeout=60)
                elif fname in DRIVE:
                    r = _drive(fname)
                else:
                    if fname not in ids:
                        raise Oops(f"Bản phát hành {DATA_TAG} thiếu file {fname}.", f"Release {DATA_TAG} has no {fname}.")
                    r = support.github(f"/repos/{support.REPO}/releases/assets/{ids[fname]}", token, "application/octet-stream", 60)
                    if getattr(r, "code", 200) in (301, 302, 303, 307, 308):
                        r = urllib.request.urlopen(urllib.request.Request(r.headers["Location"], headers=UA), timeout=60)
                _fetch(r, dest, sha, job)
            job.update(stage="Đang giải nén", stage_en="Extracting")
            target.mkdir(parents=True, exist_ok=True)
            for fname, *_ in files:
                with zipfile.ZipFile(down / fname) as z:
                    if name == "datasets":
                        job["kept"] += _unpack_datasets(z, target)
                    else:
                        z.extractall(target)
                (down / fname).unlink()
            if name == "datasets":
                (target / DATASETS_MARK).write_text("ok")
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
