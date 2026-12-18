"""webhost.py — chạy chính app.py của bản desktop trong trình duyệt (Pyodide), không cần máy chủ.

web/engine.js nhận mọi yêu cầu /api/... của giao diện Studio (qua service worker), gọi handle() ở đây; handle() dựng một yêu cầu
giả rồi chạy Handler.route của app.py, nên bản web trả đúng những gì bản desktop trả. Khác biệt duy nhất: Pyodide không mở được
luồng, nên việc nền (tạo lô, nhập bộ dữ liệu) chạy luôn trong lúc trả lời yêu cầu đã khởi động nó.
"""
import io
import json
import threading

threading.Thread.start = lambda self: self.run()   # ponytail: Pyodide không có luồng; việc nền chạy đồng bộ

import app
import p1p2web

# ---- mạng: trình duyệt không mở được socket, nên urllib đi bằng XMLHttpRequest đồng bộ (được phép trong Web Worker).
# Máy chủ ngoài đi qua /proxy của gate.js (trình duyệt chặn gọi thẳng vì CORS); "studio.local" là chính trang (Workers AI ở /ai/v1).
import urllib.error
import urllib.request
from email.message import Message

SELF = "https://studio.local"
PROXIED = ("api.anthropic.com", "api.openai.com", "generativelanguage.googleapis.com", "app.cvat.ai")


class _Resp(io.BytesIO):
    def __init__(self, url, status, head, body):
        super().__init__(body)
        self.url, self.status, self.code, self.headers = url, status, status, head

    def getcode(self):
        return self.status


def _urlopen(req, data=None, timeout=None, **_):
    from js import Uint8Array, XMLHttpRequest
    req = req if isinstance(req, urllib.request.Request) else urllib.request.Request(req, data)
    url, body = req.full_url, req.data if req.data is not None else data
    host = urllib.request.urlparse(url).hostname or ""
    to = url[len(SELF):] if url.startswith(SELF) else "/proxy?u=" + urllib.request.quote(url, safe="") if host in PROXIED else url
    x = XMLHttpRequest.new()
    x.open(req.get_method(), to, False)
    x.responseType = "arraybuffer"
    for k, v in req.header_items():
        if k.lower() not in ("user-agent", "content-length", "host", "connection"):
            x.setRequestHeader(k, v)
    x.send(Uint8Array.new(body) if body else None)
    out = bytes(Uint8Array.new(x.response).to_py()) if x.response else b""
    head = Message()
    for line in str(x.getAllResponseHeaders() or "").strip().splitlines():
        k, _, v = line.partition(":")
        head[k.strip()] = v.strip()
    if x.status == 0:
        raise urllib.error.URLError(f"không kết nối được {url}")
    if x.status >= 400:
        raise urllib.error.HTTPError(url, x.status, str(x.statusText), head, io.BytesIO(out))
    return _Resp(url, x.status, head, out)


urllib.request.urlopen = _urlopen
for _p in ("claude-cli", "codex-cli", "ollama"):   # chạy trên máy người dùng: trang web không gọi tới được
    app.prompter.PROVIDERS.pop(_p, None)

# ---- việc cần máy thật (mở thư mục, tải thành phần, đọc thư mục nuScenes trên ổ): bản web báo rõ và chỉ cách thay thế
import components
from support import Oops


def _no_folder(*_):
    raise Oops("Trình duyệt không mở được thư mục. Dữ liệu nằm trong bộ nhớ trình duyệt; tải kết quả về ở tab Bộ dữ liệu.",
               "A browser cannot open folders. Data lives in the browser's storage; download results from the Datasets tab.")


def _no_install(*_):
    raise Oops("Bản web đã có sẵn bộ nuScenes mini; Blender và asset 3D được thay bằng ảnh ghép xem nhanh. Cần đủ thì cài bản desktop.",
               "The web version already includes the nuScenes mini dataset; Blender and the 3D assets are replaced by the fast preview composite. Install the desktop app for the full set.")


def _no_import(_body):
    raise Oops("Trình duyệt không đọc được thư mục nuScenes trên ổ. Dùng các bộ có sẵn ở ô chọn bộ dữ liệu, hoặc cài bản desktop để thêm bộ mới.",
               "A browser cannot read a nuScenes folder from disk. Use the ready datasets in the dataset picker, or install the desktop app to add new ones.")


_scan = components.scan
WEB_NOTE = {"datasets": ("Bản web có bộ nuScenes mini, nạp khi mở", "The web version includes nuScenes mini, loaded on open"),
            "assets": ("Bản web dùng khối 3D đơn giản", "The web version uses simple 3D blocks"),
            "blender": ("Bản web ghép ảnh xem nhanh, không cần Blender", "The web version composites a fast preview, no Blender needed"),
            "bank": ("Chỉ có ở bản desktop", "Desktop app only")}


def _web_scan(settings, home):
    out = _scan(settings, home)
    for k, (vi, en) in WEB_NOTE.items():
        out[k] = {**out[k], "ok": k == "datasets", "auto": False, "web": vi, "web_en": en}
    return out


app.support.open_path = app.support.reveal = _no_folder
components.install, components.scan = _no_install, _web_scan
app.start_import = _no_import


class _Req(app.Handler):
    def __init__(self, method: str, path: str, body: bytes, lang: str):   # không gọi BaseHTTPRequestHandler.__init__ (không có socket)
        self.path, self.rfile, self.res = path, io.BytesIO(body), None
        self.headers = {"Host": f"localhost:{app.PORT}", "X-Lang": lang, "Content-Length": str(len(body)),
                        **({"Content-Type": "application/json"} if method == "POST" else {})}

    def send(self, code, body, ctype="application/json", extra=()):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.res = (code, body, ctype, [list(h) for h in extra])


def boot():
    """Lần đầu mở trang: ghi cảnh mẫu dựng bằng hình học (webapi.sample) thành data/mau.json."""
    app.RUNS.mkdir(parents=True, exist_ok=True)
    s = app.read_settings()
    if "ai" not in s:   # mặc định trên web: Workers AI qua gate.js nếu máy chủ có (bản công khai không có: dùng luật có sẵn)
        try:
            _urlopen(SELF + "/ai/v1/models")
            ai = {**app.prompter.DEFAULT, "provider": "custom", "base": SELF + "/ai/v1", "model": "@cf/meta/llama-3.3-70b-instruct-fp8-fast"}
        except urllib.error.URLError:
            ai = {**app.prompter.DEFAULT, "provider": "offline"}
        s.update(ai=ai, custom_key="workers-ai", cvat_mode="online", update_check=False)
        app.write_settings(s)
        app.apply_settings()
    if (app.DATA / "mau.json").is_file():
        return
    import webapi
    webapi.sample()
    ds, src = webapi.S["ds"], app.DATA / "mau"
    src.mkdir(parents=True, exist_ok=True)
    for fid, fr in ds["frames"].items():
        (src / f"{fid}.bin").write_bytes(webapi.S["mem"][f"{fid}.bin"])
        fr["bin"] = str(src / f"{fid}.bin")
    (app.DATA / "mau.json").write_text(json.dumps({"name": "mau", "frames": ds["frames"]}, ensure_ascii=False), encoding="utf-8")


def handle(method: str, path: str, body: bytes = b"", lang: str = "vi"):
    """(mã HTTP, thân, kiểu nội dung, header thêm) cho một yêu cầu /api/... hoặc /classic."""
    if path.startswith("/api/p1p2/"):   # P1–P2 bản web (webstudio/p1p2web.py)
        return (*p1p2web.handle(method, path), [])
    r = _Req(method, path, bytes(body), lang)
    r.route(method)
    res = r.res or (404, b"{}", "application/json", [])
    if res[0] == 200 and path.startswith("/api/play?") and "mode=manual" in path:   # frame có vật chèn: kèm mã ảnh ghép camera
        out = json.loads(res[1])
        if out.get("cams"):
            out["p1p2_token"] = p1p2web.remember(path.partition("?")[2])
            res = (200, json.dumps(out, ensure_ascii=False).encode(), *res[2:])
    return res
