"""Đo vì sao yêu cầu 6 car chỉ chèn được ít: chạy đúng DiverseRGBEligibility.search của nhánh p1_p2
trên nuScenes mini, chỉ thay các phép kiểm ảnh RGB (mask, ghép ảnh) bằng 'luôn đạt'.
=> số đo là TRẦN của phía LiDAR/hình học; phép kiểm RGB thật chỉ làm số này giảm thêm.
Chạy (từ p1_p2/): python -X utf8 diag_shortfall.py ../source-tool/lidar-scene-studio . nusc.json shortfall.json"""
import json, sys, time
from collections import Counter
tool, p1p2_dir, name, out = sys.argv[1:5]
sys.path[:0] = [tool, p1p2_dir]
import numpy as np
import app, p1p2, p2_render as r, strict_masks

ds = app.get_ds(name)
t0 = time.time(); bank, freq = app.get_bank(name); print('bank', len(bank), round(time.time() - t0), 's', flush=True)
cars = [d for d in bank if d['box']['label'] == 'car']
offline = {k[0] for k in strict_masks.offline_bank(None, r.QUARANTINED_DONORS)}  # kho source_bank/ hiện có
bank_cars = [d for d in cars if d['id'] in offline]
print('donor car trong source_bank', len(bank_cars), flush=True)

# Stub chỉ phần ảnh: một "view" giả cho mỗi donor, bỏ kiểm khớp hình học ảnh nguồn/đích và kiểm RGB cuối.
r.prepare_asset_views = lambda provider, core, ds, source, box, did: ([('CAM_FRONT', None, None, None, None, {'mask_sha256': did})], [])
r.donor_vehicle_returns = lambda d, views, ground: d['pts']
r.geometry = lambda *a, **k: (None, None)
r.validate_wheel_contacts = lambda *a, **k: None
r.road_appearance_qc = lambda *a, **k: None
p1p2.DiverseRGBEligibility.check = lambda self, donor, result, boxes, g: True


class Provider:
    def __init__(self, donors):
        self.keys_by_donor = {d['id']: ['CAM_FRONT'] for d in donors}
        self.assets, self.source_donors = None, donors
        self.cleaned_donors, self.source_ground = {}, {}


def frames_by_scene():
    groups = {}
    for fid, fr in ds['frames'].items():
        groups.setdefault(fr.get('group'), []).append(fid)
    return {g: sorted(v, key=lambda f: ds['frames'][f].get('ts', 0)) for g, v in groups.items()}


rows = []
rng = np.random.default_rng(0)
for group, fids in sorted(frames_by_scene().items()):
    for fid in (fids[len(fids) // 4], fids[len(fids) // 2], fids[3 * len(fids) // 4]):
        fr = ds['frames'][fid]
        row = {'scene': group, 'frame': fid, 'desc': fr.get('desc', '')[:60]}
        # A. P1 gốc của Studio, 6 car
        _, _, _, boxes, _, why, _, _ = app.play_compute(name, fid, 'p1', {'model': 'none'}, 6, 42, ['car'])
        row['p1_plain'] = sum(bool(b.get('synthetic')) for b in boxes)
        # B/C/D. search của P1–P2, RGB coi như luôn đạt; B = mọi donor car, C = 5 donor ngẫu nhiên (kho nhỏ đã duyệt),
        # D = donor car có mask trong source_bank/ (generate_source_bank.py)
        for key, donors in (('p2_all_donors', cars), ('p2_5_donors', [cars[i] for i in rng.choice(len(cars), 5, replace=False)]),
                            ('p2_source_bank', bank_cars)):
            pol = p1p2.DiverseRGBEligibility(app, ds, fid, 4, 6, Provider(donors), ('car',))
            if pol.pool_error:
                row[key] = 0; row[key + '_why'] = pol.pool_error; continue
            why = Counter()
            pol.search(ds, fid, bank, freq, 'p1', 6, 42, why=why)
            s = pol.search_stats
            row[key] = s['accepted']; row[key + '_pool'] = len(pol.bank)
            row[key + '_why'] = dict(why.most_common(6))
            row[key + '_budget_hit'] = any(ph['full_fit_attempts'] >= s['max_full_fits_per_layout'] for ph in s['phases'])
        rows.append(row)
        print(json.dumps({k: v for k, v in row.items() if not k.endswith('_why')}, ensure_ascii=False), flush=True)
open(out, 'w', encoding='utf-8').write(json.dumps(rows, ensure_ascii=False, indent=1))
print('done', flush=True)
