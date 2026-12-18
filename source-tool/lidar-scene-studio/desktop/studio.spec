# -*- mode: python -*-
# Đặc tả PyInstaller cho cả ba hệ điều hành (thư mục, không console). Chạy từ thư mục công cụ:
#   Windows: .venv-build\Scripts\pyinstaller --noconfirm desktop\studio.spec   (desktop/build_exe.ps1 làm hộ)
#   macOS, Linux: pyinstaller --noconfirm desktop/studio.spec                   (desktop/build_unix.sh làm hộ)
# Kết quả: dist/LiDAR Scene Studio/ (Windows, Linux) hoặc dist/LiDAR Scene Studio.app (macOS). Xem desktop/BUILD.md.
import os
import sys
from pathlib import Path

ROOT = Path(SPECPATH).parent   # thư mục công cụ (source-tool/lidar-scene-studio)
NAME = "LiDAR Scene Studio"
MAC, WIN = sys.platform == "darwin", sys.platform == "win32"
VERSION = os.environ.get("STUDIO_VERSION", "0.0.0")
# P1–P2 (ảnh camera, vật 3D từ GLB) ở p1_p2/ cạnh source-tool/. Mã của nó còn đọc chính file .py, .js, .html, .json của mình
# (trang chèn thêm, script Blender, mã phiên bản ảnh) nên chép nguyên file vào cạnh module. Blender và asset người dùng tự cài.
P1P2 = ROOT.parent.parent / "p1_p2"
P1P2_FILES = [(str(f), str(Path(f.relative_to(P1P2)).parent)) for f in sorted(P1P2.rglob("*"))
              if f.is_file() and f.suffix in (".py", ".js", ".html", ".json") and not f.name.startswith("test_")
              and f.relative_to(P1P2).parts[0] not in ("source_bank", "__pycache__") and
              (f.parent == P1P2 or f.relative_to(P1P2).as_posix() in ("runs/phase2c/asset_manifest.json", "runs/phase2a/audit.json", "map_expansion/source.json"))]
P1P2_MODULES = [f.stem for f in sorted(P1P2.glob("*.py")) if not f.name.startswith("test_") and f.stem != "phase2c_cycles_worker"]

a = Analysis(
    [str(ROOT / "desktop.py")],
    pathex=[str(ROOT), str(P1P2)],
    datas=[(str(ROOT / "app.html"), "."), (str(ROOT / "ui"), "ui"), (str(ROOT / "scenarios"), "scenarios"), (str(ROOT / "meshes"), "meshes")] + P1P2_FILES,
    # adapters và cvatio được import trong hàm (lúc nhập dữ liệu, lúc xuất CVAT): ghi rõ cho chắc
    hiddenimports=["adapters", "cvatio", "assistant", "prompter", "support", "scenespec", "tools", "maps", "mesh", "core", "insert",
                   "validate", "weather", "nd", "worldbake"] + P1P2_MODULES,
    # Linux dùng Qt WebEngine cho cửa sổ app nên giữ Qt; Windows (WebView2) và macOS (WKWebView) thì bỏ cho nhẹ
    excludes=["tkinter", "IPython", "pytest", "torch", "torchvision", "ultralytics"] + ([] if sys.platform.startswith("linux") else ["PyQt5", "PyQt6", "PySide2", "PySide6"]),
    noarchive=False,
)
pyz = PYZ(a.pure)
# X utf8: mã đọc file bằng read_text()/open() không ghi encoding (scenarios/*.json…) phải đọc UTF-8 như khi chạy python -X utf8
icon = str(ROOT / "ui" / "brand" / ("studio.ico" if WIN else "logo-256.png"))   # macOS: PyInstaller đổi png sang icns (cần Pillow)
exe = EXE(pyz, a.scripts, [("X utf8", None, "OPTION")], exclude_binaries=True, name=NAME, icon=icon, console=False, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name=NAME, upx=False)
if MAC:
    app = BUNDLE(coll, name=f"{NAME}.app", icon=icon, bundle_identifier="vn.labelking.lidar-scene-studio",
                 info_plist={"CFBundleShortVersionString": VERSION, "CFBundleVersion": VERSION, "NSHighResolutionCapable": True})
