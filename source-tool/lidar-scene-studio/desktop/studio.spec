# -*- mode: python -*-
# Đặc tả PyInstaller cho bản .exe (thư mục, không console). Chạy từ thư mục công cụ:
#   .venv-build\Scripts\pyinstaller --noconfirm desktop\studio.spec
# Kết quả: dist\LiDAR Scene Studio\LiDAR Scene Studio.exe (cả thư mục là bản phát hành). Xem desktop/BUILD.md.
from pathlib import Path

ROOT = Path(SPECPATH).parent   # thư mục công cụ (source-tool/lidar-scene-studio)
NAME = "LiDAR Scene Studio"

a = Analysis(
    [str(ROOT / "desktop.py")],
    pathex=[str(ROOT)],
    datas=[(str(ROOT / "app.html"), "."), (str(ROOT / "ui"), "ui"), (str(ROOT / "scenarios"), "scenarios")],
    # adapters và cvatio được import trong hàm (lúc nhập dữ liệu, lúc xuất CVAT): ghi rõ cho chắc
    hiddenimports=["adapters", "cvatio", "assistant", "scenespec", "tools", "maps", "mesh", "core", "insert", "validate", "weather", "nd"],
    excludes=["tkinter", "IPython", "pytest", "PyQt5", "PyQt6", "PySide2", "PySide6", "torch"],
    noarchive=False,
)
pyz = PYZ(a.pure)
# X utf8: mã đọc file bằng read_text()/open() không ghi encoding (scenarios/*.json…) phải đọc UTF-8 như khi chạy python -X utf8,
# không theo mã ANSI của Windows
exe = EXE(pyz, a.scripts, [("X utf8", None, "OPTION")], exclude_binaries=True, name=NAME, icon=str(ROOT / "ui" / "brand" / "studio.ico"),
          console=False, upx=False, version=None)
coll = COLLECT(exe, a.binaries, a.datas, name=NAME, upx=False)
