"""support.py — phần hỗ trợ của bản ứng dụng, app.py gọi vào: nhật ký lỗi, thông tin máy, kiểm tra bản mới, Docker và CVAT trên máy.

Nhật ký lỗi viết bằng tiếng Anh (để công cụ đọc và sửa lỗi dễ), mỗi dòng một JSON ở <thư mục dữ liệu>/logs/errors.jsonl.
Kiểm tra bản mới đọc GitHub Releases của repo nhóm; repo private nên cần token GitHub (lưu ở Cài đặt).
Chỉ thư viện chuẩn; chạy được cả khi chạy từ mã nguồn (python app.py).
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

VERSION = "0.8.11"
REPO = "AI20K-Build-Phase-Cohort-5/A-001"   # nơi phát hành bản .exe (tag studio-v<phiên bản>)
TAG = "studio-v"
DEV_EMAIL = ""   # email nhận báo lỗi; trống thì nút Gửi chỉ xuất file zip và mở thư mục chứa nó
HOME = Path(".")   # app.py đặt lại bằng thư mục dữ liệu người dùng
LOCK = threading.Lock()
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)   # gọi docker không bật cửa sổ console
# file cài của bản phát hành theo hệ điều hành: Windows bộ cài Inno Setup, macOS ổ đĩa .dmg, Linux AppImage
ASSET = {"win32": "-setup.exe", "darwin": ".dmg"}.get(sys.platform, ".AppImage")


def open_path(p) -> None:
    """Mở file, thư mục hoặc liên kết mailto: bằng ứng dụng mặc định của hệ điều hành."""
    if sys.platform == "win32":
        os.startfile(p)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(p)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def reveal(p: Path) -> None:
    """Mở thư mục chứa file và chọn sẵn file (Linux không chọn được, chỉ mở thư mục)."""
    if sys.platform == "win32":
        subprocess.run(["explorer", "/select,", str(p)], timeout=10)
    elif sys.platform == "darwin":
        subprocess.run(["open", "-R", str(p)], timeout=10)
    else:
        open_path(p.parent)


class Oops(ValueError):
    """Lỗi người dùng sửa được: câu tiếng Việt và câu tiếng Anh. Giao diện chọn theo ngôn ngữ; nhật ký lỗi luôn ghi tiếng Anh."""

    def __init__(self, vi: str, en: str):
        super().__init__(vi)
        self.en = en


# ---------------------------------------------------------------- nhật ký lỗi
def log_path() -> Path:
    return HOME / "logs" / "errors.jsonl"


def log_error(source: str, where: str, message: str, detail: str = "", level: str = "error"):
    """Ghi một dòng; giữ file dưới ~2 MB (bỏ nửa cũ). level: error (lỗi thật) | user (lỗi do thao tác, để xem chỗ nào khó hiểu)."""
    row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "level": level, "source": source, "where": str(where)[:300],
           "message": str(message)[:2000], "detail": str(detail)[-8000:], "version": VERSION}
    p = log_path()
    with LOCK:
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        if p.stat().st_size > 2_000_000:
            lines = p.read_text(encoding="utf-8").splitlines()
            p.write_text("\n".join(lines[len(lines) // 2:]) + "\n", encoding="utf-8")


def log_exception(source: str, where: str, e: BaseException):
    """Lỗi lạ (không phải Oops): ghi loại lỗi, câu gốc và traceback."""
    log_error(source, where, f"{type(e).__name__}: {e}", "".join(traceback.format_exception(e)))


def read_errors(limit: int = 500) -> list[dict]:
    p = log_path()
    rows = []
    for ln in (p.read_text(encoding="utf-8").splitlines()[-limit:] if p.exists() else []):
        try:
            rows.append(json.loads(ln))
        except ValueError:
            continue
    return rows[::-1]


def clear_errors():
    with LOCK:
        log_path().unlink(missing_ok=True)


def system_info() -> dict:
    """Thông tin cho màn Thông tin ứng dụng và cho file báo lỗi. Đường dẫn có tên người dùng Windows: chỉ nằm trong file người dùng tự gửi."""
    import numpy
    out = {"app": "LiDAR Scene Studio", "version": VERSION, "build": "exe" if getattr(sys, "frozen", False) else "source",
           "python": platform.python_version(), "numpy": numpy.__version__, "os": platform.platform(), "machine": platform.machine(),
           "data_dir": str(HOME)}
    for mod in ("scipy", "matplotlib"):
        try:
            out[mod] = __import__(mod).__version__
        except ImportError:
            out[mod] = None
    return out


def export_report(extra: dict | None = None) -> Path:
    """Gói nhật ký lỗi, đuôi app.log và thông tin máy thành một file zip ở <thư mục dữ liệu>/exports/."""
    out = HOME / "exports" / f"studio-error-report-{time.strftime('%Y%m%d-%H%M%S')}.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("system.json", json.dumps({**system_info(), **(extra or {})}, ensure_ascii=False, indent=1))
        if log_path().exists():
            z.write(log_path(), "errors.jsonl")
        app_log = HOME / "app.log"
        if app_log.exists():
            z.writestr("app.log", app_log.read_bytes()[-2_000_000:])
    return out


# ---------------------------------------------------------------- bản mới trên GitHub Releases
def vtuple(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):   # tự đi theo chuyển hướng để không gửi token sang máy chủ lưu file
        return None


def github(path: str, token: str, accept: str = "application/vnd.github+json", timeout: int = 15):
    req = urllib.request.Request("https://api.github.com" + path, headers={
        "Authorization": f"Bearer {token}", "Accept": accept, "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "LiDAR-Scene-Studio"})
    try:
        return urllib.request.build_opener(_NoRedirect).open(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308):
            return e   # file của bản phát hành: chuyển hướng sang máy chủ lưu file, đọc Location
        if e.code == 401:
            raise Oops("Token GitHub sai hoặc đã hết hạn. Tạo token mới rồi dán lại ở Cài đặt.",
                       "GitHub token is invalid or expired.") from None
        if e.code in (403, 404):
            raise Oops(f"Token GitHub không có quyền đọc repo {REPO} (cần quyền Contents: Read-only).",
                       f"GitHub token cannot read repo {REPO} (needs Contents: read). HTTP {e.code}.") from None
        raise Oops(f"GitHub báo lỗi {e.code}.", f"GitHub returned HTTP {e.code} for {path}.") from None
    except (urllib.error.URLError, OSError) as e:
        raise Oops("Không kết nối được GitHub. Kiểm tra mạng rồi thử lại.", f"Cannot reach api.github.com: {e}") from None


def check_update(token: str) -> dict:
    """Bản phát hành mới nhất có tag studio-v*, kể cả bản thử (prerelease); so với bản đang chạy."""
    if not token:
        return {"current": VERSION, "status": "no_token"}
    with github(f"/repos/{REPO}/releases?per_page=30", token) as r:
        rel = [x for x in json.loads(r.read()) if not x.get("draft") and str(x.get("tag_name", "")).startswith(TAG)]
    if not rel:
        return {"current": VERSION, "status": "none"}
    top = max(rel, key=lambda x: vtuple(x["tag_name"]))
    latest = top["tag_name"][len(TAG):]
    asset = next((a for a in top.get("assets", []) if a["name"].endswith(ASSET)), None)
    return {"current": VERSION, "status": "ok", "latest": latest, "newer": vtuple(latest) > vtuple(VERSION),
            "title": top.get("name") or top["tag_name"], "notes": (top.get("body") or "")[:6000], "url": top.get("html_url"),
            "published": top.get("published_at"), "asset": asset and {"id": asset["id"], "name": asset["name"], "size": asset["size"]}}


UPD = {"busy": False, "done": 0, "total": 0, "path": "", "error": "", "error_en": ""}


def start_download(token: str, asset: dict) -> dict:
    """Tải file setup của bản mới về <thư mục dữ liệu>/updates/ ở luồng nền; giao diện hỏi lại để lấy tiến độ."""
    if UPD["busy"]:
        return UPD
    name = re.sub(r"[^\w.\-]", "", str(asset.get("name", "")))
    if not name.endswith(ASSET) or not str(asset.get("id", "")).isdigit():
        raise Oops("Thông tin bản cập nhật không hợp lệ.", "Invalid update asset.")
    UPD.update(busy=True, done=0, total=int(asset.get("size") or 0), path="", error="", error_en="")

    def work():
        dest = HOME / "updates" / name
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            r = github(f"/repos/{REPO}/releases/assets/{asset['id']}", token, "application/octet-stream", 60)
            if getattr(r, "code", 200) in (301, 302, 303, 307, 308):
                r = urllib.request.urlopen(urllib.request.Request(r.headers["Location"], headers={"User-Agent": "LiDAR-Scene-Studio"}), timeout=60)
            part = dest.with_suffix(".part")
            with r, part.open("wb") as f:
                while chunk := r.read(1 << 16):
                    f.write(chunk)
                    UPD["done"] += len(chunk)
            part.replace(dest)
            UPD["path"] = str(dest)
        except Oops as e:
            UPD.update(error=str(e), error_en=e.en)
            log_error("server", "update.download", e.en, level="user")
        except Exception as e:
            UPD.update(error=f"Tải bản cập nhật bị lỗi: {e}", error_en=f"Update download failed: {type(e).__name__}: {e}")
            log_exception("server", "update.download", e)
        finally:
            UPD["busy"] = False
    threading.Thread(target=work, daemon=True).start()
    return UPD


def run_installer() -> dict:
    p = Path(UPD["path"])
    if not UPD["path"] or not p.is_file() or p.parent != HOME / "updates":
        raise Oops("Chưa tải xong bản cập nhật.", "The update has not been downloaded yet.")
    if sys.platform == "win32":
        os.startfile(p)   # bộ cài tự đóng app đang mở (CloseApplications) rồi cài đè
        return {"ok": True, "manual": False}
    if sys.platform != "darwin":
        p.chmod(0o755)   # AppImage tải về chưa có quyền chạy
    reveal(p) if sys.platform != "darwin" else open_path(p)   # macOS: mở .dmg để kéo app vào Applications; Linux: chỉ chỗ file mới
    return {"ok": True, "manual": True}


# ---------------------------------------------------------------- Docker và CVAT trên máy
def run(cmd: list[str], timeout: int = 20) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, creationflags=NO_WINDOW)


def docker_cli() -> str | None:
    """docker.exe: trong PATH, hoặc chỗ Docker Desktop hay cài (cho máy cài theo người dùng mà PATH chưa cập nhật)."""
    extra = [Path(b) / "resources" / "bin" / "docker.exe" for b in docker_desktop_dirs()] if sys.platform == "win32" else         [Path("/usr/local/bin/docker"), Path("/Applications/Docker.app/Contents/Resources/bin/docker")]   # macOS: app mở từ Finder không có PATH của shell
    for c in (shutil.which("docker"), *extra):
        if c and Path(c).is_file():
            return str(c)
    return None


def docker_desktop_dirs() -> list[Path]:
    return [Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Docker" / "Docker",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "DockerDesktop"]


def docker_desktop() -> Path | None:
    if sys.platform == "darwin":
        return next((a for a in (Path("/Applications/Docker.app"), Path.home() / "Applications" / "Docker.app") if a.is_dir()), None)
    if sys.platform != "win32":
        return next((a for a in (Path("/opt/docker-desktop/bin/docker-desktop"),) if a.is_file()), None)
    return next((d / "Docker Desktop.exe" for d in docker_desktop_dirs() if (d / "Docker Desktop.exe").is_file()), None)


def docker_state() -> dict:
    """Docker đã cài chưa, đang chạy chưa, và các container CVAT (tên bắt đầu bằng cvat_) đang ở trạng thái nào."""
    cli = docker_cli()
    out = {"installed": bool(cli or docker_desktop()), "cli": bool(cli), "running": False, "containers": [], "desktop": bool(docker_desktop())}
    if not cli:
        return out
    try:
        out["running"] = run([cli, "info", "--format", "{{.ServerVersion}}"], 15).returncode == 0
        if out["running"]:
            ps = run([cli, "ps", "-a", "--filter", "name=^cvat_", "--format", "{{.Names}}\t{{.State}}"])
            out["containers"] = [dict(zip(("name", "state"), ln.split("\t"))) for ln in ps.stdout.splitlines() if "\t" in ln]
    except (OSError, subprocess.TimeoutExpired):
        pass
    return out


def start_docker() -> dict:
    exe = docker_desktop()
    if not exe:
        raise Oops("Không tìm thấy Docker Desktop trên máy. Cài Docker Desktop trước (docker.com).",
                   "Docker Desktop is not installed.")
    if sys.platform.startswith("linux"):
        subprocess.Popen([str(exe)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    else:
        open_path(exe)
    return {"ok": True}


def start_cvat() -> dict:
    """Bật lại các container CVAT đã có (CVAT đã cài nhưng đang tắt, ví dụ sau khi khởi động lại máy)."""
    cli, st = docker_cli(), docker_state()
    if not cli or not st["running"]:
        raise Oops("Docker chưa chạy. Bật Docker Desktop trước.", "Docker is not running.")
    names = [c["name"] for c in st["containers"]]
    if not names:
        raise Oops("Máy chưa có CVAT. Bấm 'Cài CVAT' hoặc làm theo hướng dẫn.", "No CVAT containers found.")
    r = run([cli, "start", *names], 180)
    if r.returncode:
        raise Oops(f"Docker không bật được CVAT: {r.stderr.strip()[:400]}", f"docker start failed: {r.stderr.strip()[:400]}")
    return {"ok": True, "started": names}


INSTALL = {"busy": False, "stage": "", "stage_en": "", "error": "", "error_en": "", "done": False}


def install_cvat() -> dict:
    """Cài CVAT bằng Docker: tải mã nguồn bản phát hành mới nhất của CVAT (zip từ GitHub) vào <thư mục dữ liệu>/cvat,
    rồi `docker compose up -d` với đúng phiên bản image. Lần đầu tải vài GB image, mất 10 tới 30 phút."""
    cli, st = docker_cli(), docker_state()
    if INSTALL["busy"]:
        return INSTALL
    if not cli or not st["running"]:
        raise Oops("Docker chưa chạy. Bật Docker Desktop trước.", "Docker is not running.")
    if st["containers"]:
        raise Oops("Máy đã có CVAT. Dùng nút 'Bật CVAT'.", "CVAT containers already exist.")
    INSTALL.update(busy=True, stage="Tìm bản CVAT mới nhất", stage_en="Looking up the latest CVAT release", error="", error_en="", done=False)

    def work():
        try:
            with urllib.request.urlopen(urllib.request.Request("https://api.github.com/repos/cvat-ai/cvat/releases/latest",
                                                               headers={"User-Agent": "LiDAR-Scene-Studio"}), timeout=30) as r:
                tag = json.loads(r.read())["tag_name"]
            INSTALL.update(stage=f"Tải mã nguồn CVAT {tag}", stage_en=f"Downloading CVAT {tag} source")
            dest = HOME / "cvat"
            zpath = HOME / "cvat.zip"
            with urllib.request.urlopen(f"https://codeload.github.com/cvat-ai/cvat/zip/refs/tags/{tag}", timeout=120) as r, zpath.open("wb") as f:
                shutil.copyfileobj(r, f)
            shutil.rmtree(dest, ignore_errors=True)
            with zipfile.ZipFile(zpath) as z:
                top = z.namelist()[0].split("/")[0]
                z.extractall(HOME)
            (HOME / top).rename(dest)
            zpath.unlink()
            INSTALL.update(stage="Tải image và bật CVAT bằng Docker (lần đầu 10 tới 30 phút)",
                           stage_en="Pulling images and starting CVAT with Docker (10-30 min the first time)")
            env = {**os.environ, "CVAT_VERSION": tag}
            r = subprocess.run([cli, "compose", "up", "-d"], cwd=dest, env=env, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=3600, creationflags=NO_WINDOW)
            if r.returncode:
                raise RuntimeError(r.stderr.strip()[-800:])
            INSTALL["done"] = True
        except Exception as e:
            INSTALL.update(error=f"Cài CVAT bị lỗi: {e}", error_en=f"CVAT install failed: {type(e).__name__}: {e}")
            log_exception("server", "cvat.install", e)
        finally:
            INSTALL.update(busy=False, stage="", stage_en="")
    threading.Thread(target=work, daemon=True).start()
    return INSTALL


if __name__ == "__main__":   # tự kiểm tra, không cần mạng
    import tempfile
    HOME = Path(tempfile.mkdtemp())
    assert vtuple("studio-v0.10.2") > vtuple("0.9.9") and vtuple("0.2.0") == (0, 2, 0)
    log_error("test", "here", "boom", level="user")
    try:
        raise RuntimeError("x")
    except RuntimeError as e:
        log_exception("test", "there", e)
    rows = read_errors()
    assert [r["where"] for r in rows] == ["there", "here"] and "Traceback" in rows[0]["detail"]
    assert zipfile.ZipFile(export_report()).namelist()[:2] == ["system.json", "errors.jsonl"]
    assert check_update("")["status"] == "no_token"
    print("OK")
