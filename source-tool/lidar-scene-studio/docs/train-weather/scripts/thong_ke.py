"""Thống kê lượt 3: trung bình ± độ lệch chuẩn qua 3 seed, KTC 95% và kiểm định t ghép cặp theo seed.
python3 thong_ke.py data/luot3/tung_seed.csv data/luot3/thong_ke_ghep_cap.csv"""
import csv, math, statistics as st, sys
from scipy import stats
src, out = sys.argv[1], sys.argv[2]
d = {(r['arm'], int(r['seed']), r['set'], r['bin']): r for r in csv.DictReader(open(src))}
sets = sorted({k[2] for k in d}); bins = ['all', '0-20m', '20-30m', '30-40m']
mets = ['car', 'truck', 'pedestrian', 'cyclist', 'mAP3', 'mAP4']
rows = []
for se in sets:
    for b in bins:
        if ('A', 1, se, b) not in d: continue
        for m in mets:
            v = {a: [float(d[(a, s, se, b)][m]) for s in (1, 2, 3)] for a in 'ANW'}
            r = {'set': se, 'bin': b, 'metric': m}
            for a in 'ANW':
                r[a + '_mean'] = round(st.mean(v[a]), 4); r[a + '_sd'] = round(st.stdev(v[a]), 4)
            for x, y in [('W', 'A'), ('W', 'N'), ('N', 'A')]:
                df = [p - q for p, q in zip(v[x], v[y])]; mu = st.mean(df)
                h = stats.t.ppf(.975, 2) * st.stdev(df) / math.sqrt(3)
                r[f'{x}-{y}'] = round(mu, 4); r[f'{x}-{y}_ci_lo'] = round(mu - h, 4); r[f'{x}-{y}_ci_hi'] = round(mu + h, 4)
                r[f'{x}-{y}_p'] = round(stats.ttest_rel(v[x], v[y]).pvalue, 4)
                r[f'{x}-{y}_rel_%'] = round(100 * mu / st.mean(v[y]), 2)
            rows.append(r)
w = csv.DictWriter(open(out, 'w', newline=''), fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
print(len(rows), 'dòng ->', out)
