#!/bin/sh
# Dựng bản web của Studio vào webstudio/dist: giao diện ui/ của bản desktop + app.py và các module nó cần, chạy bằng Pyodide.
# Chạy lại mỗi khi sửa ui/ hoặc file .py:  sh webstudio/build.sh   rồi deploy:  npx wrangler@4 deploy --config webstudio/wrangler.jsonc
set -e
cd "$(dirname "$0")/.."
OUT=webstudio/dist
mkdir -p "$OUT" && find "$OUT" -mindepth 1 -maxdepth 1 ! -name data -exec rm -rf {} + && mkdir -p "$OUT/app"   # giữ data/ (pack_data.py, vài trăm MB)
cp -r ui "$OUT/ui"
cp webstudio/sw.js webstudio/engine.js webstudio/boot.js "$OUT/"
PY="webhost app adapters assistant components core cvatio insert maps mesh nd prompter scenespec support tools validate weather webapi"
for m in $PY; do cp "$m.py" "$OUT/app/"; done
cp webstudio/p1p2web.py "$OUT/app/"
cp -r meshes scenarios "$OUT/app/"
cp app.html "$OUT/app/"
# trang: giao diện chỉ nạp sau khi boot.js nối xong service worker và engine
BOOT='<script src="/boot.js" data-main="/ui/studio/js/main.js"></script>'
sed "s#<script type=\"module\" src=\"/ui/studio/js/main.js\"></script>#$BOOT#" ui/studio/index.html > "$OUT/index.html"
grep -q boot.js "$OUT/index.html"
sed 's#<script src="ui/i18n-en.js"></script>#<script src="/boot.js"></script>&#' app.html > "$OUT/classic.html"   # giao diện cũ
grep -q boot.js "$OUT/classic.html"
(cd "$OUT/app" && find . -type f | sed 's#^\./##' | sort | python -c "import json,sys; print(json.dumps(sys.stdin.read().split()))" > files.json)
echo "webstudio/dist: $(find "$OUT" -type f | wc -l | tr -d ' ') file, $(du -sh "$OUT" | cut -f1)"
