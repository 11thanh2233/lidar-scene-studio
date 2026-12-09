"""make_wizard.py — dựng ảnh cho bộ cài (Inno Setup) từ hình Hairline "scan" và logo, theo token màu sáng/tối của app.

  .venv-build\\Scripts\\python desktop/make_wizard.py

Ra desktop/wizard/*.bmp (đã gitignore): ảnh lớn 164 × 314 (trang chào/kết thúc), ảnh nhỏ 55 × 55 (góc trên các trang),
mỗi loại ở 100 % và 200 % DPI, bản sáng và bản tối (Inno chọn theo giao diện Windows). build_exe.ps1 gọi script này.
Cần Microsoft Edge (có sẵn trên Windows) và Pillow.
"""
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

TOOL = Path(__file__).resolve().parent.parent
OUT = TOOL / "desktop" / "wizard"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
UI = (TOOL / "ui").as_uri()

PAGE = """<!doctype html><html data-mode="{mode}"><head><meta charset="utf-8">
<link rel="stylesheet" href="{ui}/tokens.css"><style>
html, body {{ margin: 0; block-size: 100%; background: var(--color-paper); overflow: hidden; }}
.large {{ inline-size: 164px; block-size: 314px; display: flex; flex-direction: column; align-items: center; justify-content: space-between; overflow: hidden; }}
.large .art {{ flex: none; inline-size: 196px; margin-block-start: 72px; }}
.large img {{ inline-size: 40px; margin-block-end: 22px; }}
.small {{ inline-size: 55px; block-size: 55px; display: grid; place-items: center; }}
.small img {{ inline-size: 44px; }}
</style></head><body><div class="{kind}">{body}</div>
<script src="{ui}/illustrations/hairline-kernel.js"></script><script src="{ui}/illustrations/host.js"></script>
<script src="{ui}/illustrations/scan.js"></script></body></html>"""
KINDS = {"large": (164, 314, '<div class="art" data-illustration="scan"></div><img src="{ui}/brand/logo.svg" alt="">'),
         "small": (55, 55, '<img src="{ui}/brand/logo.svg" alt="">')}

OUT.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory() as t:
    for mode in ("light", "dark"):
        for kind, (w, h, body) in KINDS.items():
            html = Path(t) / f"{mode}-{kind}.html"
            html.write_text(PAGE.format(mode=mode, ui=UI, kind=kind, body=body.format(ui=UI)), encoding="utf-8")
            for scale in (1, 2):
                png = Path(t) / f"{mode}-{kind}-{scale}.png"
                # virtual-time-budget: chờ lò xo của hình Hairline đứng yên; cửa sổ ≥ 240 px vì Edge treo khi cửa sổ quá nhỏ (chụp to rồi cắt)
                subprocess.run([EDGE, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--allow-file-access-from-files",
                                f"--force-device-scale-factor={scale}", f"--window-size={max(w, 240)},{max(h, 240)}", "--virtual-time-budget=3000",
                                f"--screenshot={png}", html.as_uri()], check=True, capture_output=True, timeout=60)
                name = f"{kind}{'' if scale == 1 else '@2x'}{'-dark' if mode == 'dark' else ''}.bmp"
                Image.open(png).convert("RGB").crop((0, 0, w * scale, h * scale)).save(OUT / name)
                print(OUT / name)
