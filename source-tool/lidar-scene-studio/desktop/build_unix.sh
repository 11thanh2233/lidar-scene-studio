#!/bin/sh
# Dựng bản cài macOS (.dmg) hoặc Linux (.AppImage). Chạy từ thư mục công cụ: sh desktop/build_unix.sh 0.3.0
# Cần Python 3.11+; Linux cần thêm appimagetool trong PATH (workflow release tự tải). Bản không ký: macOS sẽ hỏi lần mở đầu.
set -eu
VERSION="${1:-0.3.0}"
cd "$(dirname "$0")/.."
python3 -m venv .venv-build
. .venv-build/bin/activate
pip install --upgrade pip
pip install -r desktop/requirements-build.txt
[ "$(uname)" = "Linux" ] && pip install "pywebview[qt]"
python test_selfcheck.py | grep -qx OK || { echo "test_selfcheck.py khong ra OK"; exit 1; }
STUDIO_VERSION="$VERSION" pyinstaller --noconfirm --clean desktop/studio.spec
if [ "$(uname)" = "Darwin" ]; then
  # ổ đĩa .dmg: app và lối tắt tới Applications để kéo thả
  rm -rf dist/dmg && mkdir -p dist/dmg && cp -R "dist/LiDAR Scene Studio.app" dist/dmg/ && ln -s /Applications dist/dmg/Applications
  hdiutil create -volname "LiDAR Scene Studio" -srcfolder dist/dmg -ov -format UDZO "dist/LiDAR-Scene-Studio-$VERSION.dmg"
  echo "Xong: dist/LiDAR-Scene-Studio-$VERSION.dmg"
else
  # AppImage: thư mục AppDir có AppRun, file .desktop và icon
  D=dist/AppDir; rm -rf "$D" && mkdir -p "$D/usr"
  cp -R "dist/LiDAR Scene Studio/." "$D/usr/"
  cp ui/brand/logo-256.png "$D/lidar-scene-studio.png"
  printf '[Desktop Entry]
Type=Application
Name=LiDAR Scene Studio
Exec=AppRun
Icon=lidar-scene-studio
Categories=Science;Graphics;
' > "$D/lidar-scene-studio.desktop"
  printf '#!/bin/sh
exec "$(dirname "$(readlink -f "$0")")/usr/LiDAR Scene Studio" "$@"
' > "$D/AppRun" && chmod +x "$D/AppRun"
  ARCH=x86_64 appimagetool "$D" "dist/LiDAR-Scene-Studio-$VERSION-x86_64.AppImage"
  echo "Xong: dist/LiDAR-Scene-Studio-$VERSION-x86_64.AppImage"
fi
