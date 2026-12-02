#!/bin/sh
# Chép các module Python của pipeline vào web/py/ để thư mục web/ tự đứng được khi đưa lên máy chủ tĩnh (Vercel, GitHub Pages...).
# Chạy lại mỗi khi sửa file .py ở thư mục cha:  sh web/sync.sh
cd "$(dirname "$0")/.." && mkdir -p web/py && cp nd.py core.py adapters.py insert.py mesh.py validate.py weather.py webapi.py web/py/ && echo "web/py: $(ls web/py | wc -l | tr -d ' ') file"
