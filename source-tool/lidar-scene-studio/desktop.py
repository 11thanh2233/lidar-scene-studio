"""desktop.py — mở LiDAR Scene Studio thành cửa sổ ứng dụng; đây là điểm vào của bản .exe (xem desktop/BUILD.md).

  python desktop.py          # chạy thử từ mã nguồn, cần: pip install pywebview

Server của app.py chạy trong chính tiến trình này (luồng nền, 127.0.0.1); cửa sổ là WebView2 (Windows), WKWebView (macOS)
hoặc Qt WebEngine (Linux) qua pywebview.
Đóng cửa sổ là tắt hẳn. Bản đóng gói ghi dữ liệu vào thư mục người dùng (user_data(): Windows %LOCALAPPDATA%,
macOS ~/Library/Application Support, Linux ~/.local/share) gồm data/, runs/, settings.json, app.log.
"""
import json
import os
import sys
import threading
import urllib.request
import webbrowser
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)
if sys.argv[1:2] == ["--p2-render"]:   # P1–P2 gọi lại chính file .exe để dựng ảnh ghép từ ảnh thật ở tiến trình riêng
    import runpy
    sys.argv = ["p2_render.py", *sys.argv[2:]]
    if sys.stdout is None:   # bản không console: stdout đã chuyển vào worker.log hoặc không có
        sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")
    runpy.run_module("p2_render", run_name="__main__")
    sys.exit()


def user_data() -> Path:
    """Thư mục dữ liệu người dùng theo quy ước từng hệ điều hành."""
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "LiDAR Scene Studio"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "LiDAR Scene Studio"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "lidar-scene-studio"


if FROZEN:
    os.environ.setdefault("STUDIO_HOME", str(user_data()))
HOME = Path(os.environ.get("STUDIO_HOME") or Path(__file__).resolve().parent)
for d in ("data", "runs"):
    (HOME / d).mkdir(parents=True, exist_ok=True)
if FROZEN:   # PyInstaller cho matplotlib thư mục tạm mới mỗi lần mở -> dựng lại bộ đệm font (~1 phút) mỗi lần; giữ nó lại
    os.environ["MPLCONFIGDIR"] = str(HOME / "matplotlib")
if FROZEN or sys.stdout is None:   # bản không có cửa sổ console: print và traceback ghi vào app.log
    sys.stdout = sys.stderr = open(HOME / "app.log", "a", encoding="utf-8", buffering=1)

from http.server import ThreadingHTTPServer  # noqa: E402

OWN = []     # server do chính tiến trình này bật (None: dùng lại Studio đang chạy)
app = None   # nạp trong start(): numpy, scipy, matplotlib mất vài giây, nên cửa sổ hiện trước
TITLE = "LiDAR Scene Studio"
FIRST = FROZEN and not (HOME / "matplotlib").is_dir()   # lần mở đầu: matplotlib phải dựng bộ đệm font, mất 1–2 phút


def boot_lang() -> str:
    """Ngôn ngữ cho trang chờ: lần trước app dùng gì (settings.json), không có thì theo bộ cài (studio.ini)."""
    try:
        lang = json.loads((HOME / "settings.json").read_text(encoding="utf-8")).get("lang")
    except (OSError, ValueError):
        lang = None
    ini = Path(sys.executable).parent / "studio.ini"
    if not lang and FROZEN and ini.is_file():
        lang = "en" if "lang=en" in ini.read_text(encoding="utf-8", errors="ignore") else "vi"
    return "en" if lang == "en" else "vi"


BOOT_TXT = {"vi": ("Đang mở LiDAR Scene Studio…", "Lần đầu mở mất 1–2 phút, bạn đợi chút nhé!"),
            "en": ("Opening LiDAR Scene Studio…", "The first launch takes 1–2 minutes, please hang on!")}
# trang chờ trong lúc nạp app; màu viết thẳng (giá trị của token paper, ink, muted) vì trang này chưa có tokens.css
BOOT = """<!doctype html><html lang="{lang}"><meta charset="utf-8"><title>LiDAR Scene Studio</title>
<style>body{{margin:0;height:100vh;display:grid;place-items:center;background:#0b1317;color:#e9eff2;font:15px "Segoe UI",system-ui,-apple-system,sans-serif}}
h1{{font-size:20px;font-weight:400;margin:0 0 8px}}p{{color:#8ea3ad;margin:0}}</style>
<div style="text-align:center"><h1>{title}</h1>{note}</div>"""


def boot_page() -> str:
    lang = boot_lang()
    title, note = BOOT_TXT[lang]
    return BOOT.format(lang=lang, title=title, note=f"<p>{note}</p>" if FIRST else "")


def studio_at(port: int) -> bool:
    """Cổng này đang là một Studio khác (mở app lần hai): dùng lại server đó, chỉ mở thêm cửa sổ."""
    try:
        with urllib.request.urlopen(f"http://localhost:{port}/api/settings", timeout=2) as r:
            return "home" in json.loads(r.read())
    except (OSError, ValueError):
        return False


def serve(handler) -> tuple[int, ThreadingHTTPServer | None]:
    for port in (app.PORT, 0):   # cổng quen thuộc 8932 (mcp_server.py gọi vào đây); bận thì lấy cổng trống
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", port), handler)
        except OSError:
            if port and studio_at(port):
                return port, None
            continue
        app.PORT = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return app.PORT, srv
    raise OSError("Không mở được cổng nào trên 127.0.0.1.")


class Api:
    """Những việc trang web không tự làm được, gọi từ JS qua window.pywebview.api."""

    def pick_folder(self, start: str = ""):
        r = webview.windows[0].create_file_dialog(webview.FileDialog.FOLDER, directory=start or "")
        return r[0] if r else None

    def open_cvat(self, url: str = ""):
        """Mở CVAT trong cửa sổ của chính app: chung cookie, nên đăng nhập ở đây thì nút Đẩy sang CVAT dùng được phiên đó."""
        url = url if url.startswith(app.CVAT) else app.CVAT
        webview.create_window("CVAT", url, width=1400, height=900)

    def open_url(self, url: str = ""):
        """Trang ngoài (CVAT online, tải Docker Desktop, bản phát hành): mở bằng trình duyệt mặc định, chỉ https."""
        if url.startswith("https://"):
            webbrowser.open(url)

    def restart(self):
        """Mở lại app sau khi tải thành phần bổ sung: P1–P2 chỉ dựng lúc khởi động."""
        import subprocess
        subprocess.Popen([sys.executable] + ([] if FROZEN else [str(Path(__file__).resolve())]), cwd=str(Path.cwd()))
        self.quit()

    def quit(self):
        """Đóng app để bộ cài bản mới ghi đè được file."""
        for w in list(webview.windows):
            w.destroy()


def p1p2_handler():
    """P1–P2 khi máy có thành phần bổ sung (components.py): Blender + asset 3D thì dựng vật từ GLB; kho ảnh mẫu thì ghép
    ảnh từ ảnh thật. Không có gì thì chạy Studio như cũ."""
    import components
    c = components.scan(app.read_settings(), HOME)
    mesh = c["blender"]["ok"] and c["assets"]["ok"]
    app.P1P2 = {"on": False, "mesh": mesh, "photo": c["bank"]["ok"]}
    if not FROZEN:   # chạy từ mã nguồn: p1_p2/ ở gốc repo
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "p1_p2"))
    if not (mesh or c["bank"]["ok"]):
        return app.Handler
    os.environ["P1P2_ASSETS"] = c["assets"]["path"]
    os.environ["P1P2_SOURCE_BANK"] = c["bank"]["path"]   # p2_render chạy ở tiến trình con cũng đọc biến này
    try:
        import p1p2
        bank = HOME / "p1p2_bank"
        bank.mkdir(exist_ok=True)
        bridge = p1p2.Bridge(app, Path(app.__file__).resolve().parent, bank, Path(sys.executable), 4,
                             Path(c["blender"]["path"]) if mesh else None, state_dir=app.RUNS / "p1p2_state")
        p1p2.configure_batch_metadata(app)
    except Exception:
        import traceback
        traceback.print_exc()
        app.P1P2["error"] = True
        return app.Handler
    app.P1P2["on"] = True
    print(f"P1–P2: {c['blender']['path'] if mesh else 'không có vật 3D'}, kho ảnh mẫu {c['bank']['ok']}", flush=True)
    return p1p2.handler(app, bridge)


def start() -> str:
    """Nạp app, bật server; trả địa chỉ trang. localhost, không phải 127.0.0.1: cookie CVAT (localhost:8080) mới gửi kèm."""
    global app
    import app as mod
    app = mod
    app.apply_settings()
    port, srv = serve(p1p2_handler())
    OWN.append(srv)
    url = f"http://localhost:{port}/"
    print(f"{TITLE}: {url}  dữ liệu ở {HOME}", flush=True)
    return url


if __name__ == "__main__":
    try:
        import webview
        webview.settings["ALLOW_DOWNLOADS"] = True   # nút Tải file xuất, báo cáo
        win = webview.create_window(TITLE, html=boot_page(), js_api=Api(), width=1440, height=920, min_size=(1024, 680), background_color="#0b1317")
        # start() chạy ở luồng riêng sau khi cửa sổ hiện; nhớ cài đặt giao diện và phiên CVAT giữa các lần mở (storage_path)
        webview.start(lambda: win.load_url(start()), private_mode=False, storage_path=str(HOME / "webview"))
    except Exception as e:  # máy thiếu WebView2: mở bằng trình duyệt mặc định, server chạy tới khi tắt tiến trình
        print(f"Không mở được cửa sổ ứng dụng ({e}); mở bằng trình duyệt.", flush=True)
        webbrowser.open(start())
        if any(OWN):
            threading.Event().wait()
