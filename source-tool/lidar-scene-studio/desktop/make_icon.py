"""make_icon.py — dựng ui/brand/studio.ico và logo-256.png từ hai file SVG logo (cần Microsoft Edge có sẵn trên Windows).

  python desktop/make_icon.py

Cỡ ≥ 48 px lấy từ logo.svg, cỡ ≤ 32 px lấy từ logo-small.svg (nét dày hơn, đọc được ở 16 px).
Chỉ chạy lại khi sửa logo; file .ico đã có sẵn trong repo.
"""
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

BRAND = Path(__file__).resolve().parent.parent / "ui" / "brand"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"


def render(svg: Path, out: Path):
    html = out.with_suffix(".html")
    html.write_text(f'<html><body style="margin:0"><img src="{svg.as_uri()}" style="position:fixed;left:0;top:0;width:256px;height:256px"></body></html>', encoding="utf-8")
    subprocess.run([EDGE, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--default-background-color=00000000",
                    "--force-device-scale-factor=1", "--window-size=256,256", f"--screenshot={out}", html.as_uri()], check=True, capture_output=True)
    return Image.open(out).convert("RGBA")


with tempfile.TemporaryDirectory() as t:
    big, small = render(BRAND / "logo.svg", Path(t) / "a.png"), render(BRAND / "logo-small.svg", Path(t) / "b.png")
big.save(BRAND / "logo-256.png")
icons = [(big if s >= 48 else small).resize((s, s), Image.LANCZOS) for s in (256, 128, 64, 48, 32, 24, 16)]
icons[0].save(BRAND / "studio.ico", sizes=[i.size for i in icons], append_images=icons[1:])
print(BRAND / "studio.ico")
