"""desktop.py — mở LiDAR Scene Studio thành cửa sổ ứng dụng; đây là điểm vào của bản .exe (xem desktop/BUILD.md).

  python desktop.py          # chạy thử từ mã nguồn, cần: pip install pywebview

Server của app.py chạy trong chính tiến trình này (luồng nền, 127.0.0.1); cửa sổ là WebView2 có sẵn trên Windows 10/11.
Đóng cửa sổ là tắt hẳn. Bản .exe ghi dữ liệu vào %LOCALAPPDATA%/LiDAR Scene Studio (data/, runs/, settings.json, app.log).
"""
import json
import os
import sys
import threading
import urllib.request
import webbrowser
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)
if FROZEN:
    os.environ.setdefault("STUDIO_HOME", str(Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "LiDAR Scene Studio"))
HOME = Path(os.environ.get("STUDIO_HOME") or Path(__file__).resolve().parent)
for d in ("data", "runs"):
    (HOME / d).mkdir(parents=True, exist_ok=True)
if FROZEN or sys.stdout is None:   # bản không có cửa sổ console: print và traceback ghi vào app.log
    sys.stdout = sys.stderr = open(HOME / "app.log", "a", encoding="utf-8", buffering=1)

from http.server import ThreadingHTTPServer  # noqa: E402

import app  # noqa: E402

TITLE = "LiDAR Scene Studio"


def studio_at(port: int) -> bool:
    """Cổng này đang là một Studio khác (mở app lần hai): dùng lại server đó, chỉ mở thêm cửa sổ."""
    try:
        with urllib.request.urlopen(f"http://localhost:{port}/api/settings", timeout=2) as r:
            return "home" in json.loads(r.read())
    except (OSError, ValueError):
        return False


def serve() -> tuple[int, ThreadingHTTPServer | None]:
    for port in (app.PORT, 0):   # cổng quen thuộc 8932 (mcp_server.py gọi vào đây); bận thì lấy cổng trống
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", port), app.Handler)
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


if __name__ == "__main__":
    app.apply_settings()
    port, srv = serve()
    url = f"http://localhost:{port}/"   # localhost, không phải 127.0.0.1: cookie CVAT (localhost:8080) mới gửi kèm
    print(f"{TITLE}: {url}  dữ liệu ở {HOME}", flush=True)
    try:
        import webview
        webview.settings["ALLOW_DOWNLOADS"] = True   # nút Tải file xuất, báo cáo
        webview.create_window(TITLE, url, js_api=Api(), width=1440, height=920, min_size=(1024, 680), background_color="#0b1317")
        webview.start(private_mode=False, storage_path=str(HOME / "webview"))   # nhớ cài đặt giao diện và phiên CVAT giữa các lần mở
    except Exception as e:  # máy thiếu WebView2: mở bằng trình duyệt mặc định, server vẫn chạy tới khi tắt tiến trình
        print(f"Không mở được cửa sổ ứng dụng ({e}); mở bằng trình duyệt.", flush=True)
        webbrowser.open(url)
        if srv:
            threading.Event().wait()
    if srv:
        srv.shutdown()
