#!/bin/sh
# Chạy lại toàn bộ thí nghiệm baseline -> pilot trên một dataset.json. Mặc định: bộ VF của khoá học.
#   sh run_all.sh                 # dùng data/vf.json
#   OUT=out_nusc PY="python3 -I" sh run_all.sh data/nusc.json   # sau khi chạy adapters.py nusc
set -e
cd "$(dirname "$0")"
DS=${1:-data/vf.json}
K=3
PY=${PY:-python3}
OUT=${OUT:-out}
LIMIT=${LIMIT:-30}   # số scene đưa sang CVAT / trang duyệt
SEED=42

$PY test_selfcheck.py
if [ "$DS" = data/vf.json ] && [ ! -f data/vf.json ]; then
  $PY adapters.py vf --data ../../../day13/Data-VF \
    --labels ../../../day14-qc/B/final.json ../../../day13/prelabel/final.json ../../../day14-qc/final.json --out data/vf.json
fi

# 1. Chèn vật: baseline B0 và pilot P1 trên cùng scene đích, cùng vật nguồn, cùng seed
$PY insert.py --ds "$DS" --out $OUT/b0 --mode b0 --k $K --seed $SEED
$PY insert.py --ds "$DS" --out $OUT/p1 --mode p1 --k $K --seed $SEED
$PY insert.py --ds "$DS" --out $OUT/p1_bal --mode p1 --k $K --seed $SEED --balance

# 2. Checker: scene tổng hợp, nhãn thật (tỉ lệ cờ nền), bẫy (recall)
for d in b0 p1 p1_bal; do $PY validate.py check --ds $OUT/$d/dataset.json > /dev/null; done
$PY validate.py real --ds "$DS" --out $OUT/real > /dev/null
$PY validate.py traps --ds $OUT/p1/dataset.json --out $OUT/traps --seed $SEED
$PY validate.py check --ds $OUT/traps/dataset.json --answer $OUT/traps/MANIFEST.csv > /dev/null

# 3. Thời tiết: baseline bỏ đều, pilot sương + mưa; stress test nhãn sống sót
$PY weather.py apply --ds $OUT/p1/dataset.json --out $OUT/p1_naive30 --model naive --p 0.3 --seed $SEED
$PY weather.py apply --ds $OUT/p1/dataset.json --out $OUT/p1_fog50 --model fog --v 50 --seed $SEED
$PY weather.py apply --ds $OUT/p1/dataset.json --out $OUT/p1_rain25 --model rain --rate 25 --seed $SEED
$PY weather.py stress --ds "$DS" --out $OUT/stress --seed $SEED > /dev/null
$PY tools.py survival --csv $OUT/stress/label_survival.csv --out $OUT/stress/label_survival.png

# 4. Tool phụ: cân bằng lớp, CVAT, trang duyệt (trên bộ bẫy để đo luôn độ tỉnh của người duyệt), báo cáo
$PY tools.py balance --real "$DS" --syn $OUT/p1_bal/dataset.json --out $OUT/balance
$PY tools.py cvat --ds $OUT/p1/dataset.json --out $OUT/cvat_p1 --limit $LIMIT
$PY tools.py review --ds $OUT/traps/dataset.json --out $OUT/review --limit $LIMIT
$PY tools.py report --runs "B0 GT-sampling=$OUT/b0" "P1 pilot=$OUT/p1" "P1 ưu tiên lớp hiếm=$OUT/p1_bal" --out $OUT/REPORT.md
if grep -q '"map_root"' "$DS"; then   # có bản đồ: tâm vật nằm ngoài vùng lái được, nhãn thật so với B0 và P1
  { $PY tools.py offroad --ds "$DS"; $PY tools.py offroad --ds $OUT/b0/dataset.json --synthetic-only
    $PY tools.py offroad --ds $OUT/p1/dataset.json --synthetic-only; } > $OUT/offroad.json
fi
echo
cat $OUT/real/summary.json $OUT/traps/summary.json
