"""Replay the installed P1/P2 HTTP API on real local nuScenes frames."""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import numpy as np
from PIL import Image, ImageDraw

from p1p2 import Bridge, CAMERAS, GEOM, handler, read, write
from p2_render import rgb
from p2_classes import LANE_VEHICLES

DEFAULT_CASES = (
    ('88449a5cb1644a199c1c11f6ac034867', 6, 42),
    ('88449a5cb1644a199c1c11f6ac034867', 5, 43),
    ('96d915e8b7e44bacba3c78e76a924e5c', 3, 42),
    ('a34fabc7aa674713b71f98ec541eb2d4', 1, 42),
    ('88449a5cb1644a199c1c11f6ac034867', 3, 42),
    ('6ff9723a60bf4e14b328b3b19f04dc32', 6, 43),
)


def request(base, route, query=None, body=None, binary=False):
    url = base + route + ('?' + urllib.parse.urlencode(query) if query else '')
    req = urllib.request.Request(url)
    if body is not None:
        req.data = json.dumps(body).encode()
        req.add_header('Content-Type', 'application/json')
    with urllib.request.urlopen(req, timeout=360) as response:
        content = response.read()
    return content if binary else json.loads(content)


def comparison(job, choices, path):
    width, panel_height = 1520, 460
    sheet = Image.new('RGB', (width, panel_height * len(choices)), '#151e27')
    draw = ImageDraw.Draw(sheet)
    for row, (name, camera) in enumerate(choices):
        for col, key in enumerate(('original', 'after')):
            with Image.open(job/camera[key]) as image:
                thumbnail = image.convert('RGB')
            thumbnail.thumbnail((740, 420))
            x, y = col*760 + 10, row*panel_height
            draw.text((x, y+8), name + (' / TRUOC' if col == 0 else ' / SAU'), fill='white')
            sheet.paste(thumbnail, (x, y+28))
    sheet.save(path, quality=94)


def inspect_case(base, bridge, ds, query, view, out):
    token = view['p1p2_token']
    report = request(base, '/api/p1p2/render', {'token':token})
    assert report['p1_token'] == token and report['training_ready'] is False
    snapshot = bridge.get(token)
    bridge.verify_report(snapshot, report)
    job = snapshot['job']
    req = read(job/'input.json')
    objects = {box['object_id']:box for box in view['boxes'] if box['syn']}
    assert len(objects) == report['synthetic_count']
    pairs = {(row['object_id'], row['camera']):row for row in report['records']}
    assert set(pairs) == {(index, name) for index in objects for name in CAMERAS}
    for (index, name), row in pairs.items():
        assert row['donor_id'] == objects[index]['donor_id']
        if row['status'] == 'NOT_RENDERED':
            assert row['reason']
        elif row['status'] == 'FULLY_OCCLUDED_ESTIMATED':
            assert row['occluded'] and row['mask_pixels'] == 0 and row['occlusion_fraction'] == 1
        elif row['status'] == 'RENDERED_REVIEW_ONLY':
            assert row['mask_pixels'] > 0
            road = row['box']['p2_ground']
            if row['box'].get('mesh'):
                assert row['method'] == 'MESH_3D_REVIEW_ONLY'
            else:
                contact = row['target_wheel_contact']
                assert contact['contacts_in_frame'] > 0
                assert -.040001 <= contact['min_gap_m'] <= contact['max_gap_m'] <= .040001
                if row['class'] in LANE_VEHICLES:
                    assert abs(road['lane_delta_deg']) <= 15.000001
            assert row['box']['p2_ground']['map_basis'] != 'UNAVAILABLE'
            assert {key:row['box'][key] for key in GEOM} == objects[index]['pose_3d']
    changed = []
    for name, camera in report['cameras'].items():
        original_path = bridge.app._abs(ds, req['frame']['cams'][name]['path'])
        assert original_path.read_bytes() == (job/camera['original']).read_bytes()
        before, after = rgb(job/camera['original']), rgb(job/camera['after'])
        delta = np.any(before != after, axis=2)
        union = np.zeros(delta.shape, bool)
        for index in objects:
            row = pairs[index, name]
            if 'mask' not in row:
                continue
            with Image.open(job/row['mask']) as image:
                mask = np.asarray(image.convert('L')) != 0
            assert not np.any(mask & union)
            assert int(mask.sum()) == row['mask_pixels']
            assert bool(np.any(delta & mask)) == (row['status'] == 'RENDERED_REVIEW_ONLY')
            union |= mask
        if camera['contact_shadow_mask']:
            with Image.open(job/camera['contact_shadow_mask']) as image:
                shadow = np.asarray(image.convert('L')) != 0
            assert not np.any(shadow & union)
            union |= shadow
        assert not np.any(delta & ~union)
        if camera['changed']:
            binary = request(base, '/api/p1p2/rgb', {'token':token, 'camera':name, 'kind':'after'}, binary=True)
            assert binary == (job/camera['after']).read_bytes()
            changed.append((name, camera))
    label = query['labels'] or (json.loads(query['picks'])[0]['label'] if query['mode']=='manual' else '')
    suffix = '' if label=='car' else '_'+(label or 'all')
    case = out / f"{query['scene'][:8]}_{query['mode']}_{report['requested_objects']}_{query['seed']}{suffix}"
    case.mkdir(exist_ok=True)
    write(case/'report.json', report)
    if changed:
        comparison(job, changed, case/'before_after.jpg')
        for name, camera in changed:
            for filename in (camera['original'], camera['after'], camera['contact_shadow_mask']):
                if filename:
                    shutil.copyfile(job/filename, case/filename)
        for row in report['records']:
            if row.get('mask'):
                shutil.copyfile(job/row['mask'], case/row['mask'])
    if report['export_review_allowed'] and not report['shortfall']:
        payload = {**query, 'p1p2_token':token, 'kind':'cvat'}
        try:
            request(base, '/api/play/export', body=payload)
            raise AssertionError('CVAT export opened before visual review')
        except urllib.error.HTTPError as exc:
            assert exc.code == 400
        request(base, '/api/p1p2/review', body={'token':token, 'decision':'approve'})
        exports = request(base, '/api/play/export', body=payload)
        for filename in exports['files']:
            content = request(base, exports['file_base']+'/'+filename, binary=True)
            (case/filename).write_bytes(content)
        review = read(case/'review.json')
        for row in review['inserted_annotations_2d']:
            assert sum(n for _, n in row['visible_mask_rle']['runs']) == pairs[row['object_id'], row['camera']]['mask_pixels']
        try:
            request(base, '/api/play/export', body={**payload, 'seed':str(int(query['seed'])+1)})
            raise AssertionError('CVAT accepted a prior pose token with new parameters')
        except urllib.error.HTTPError as exc:
            assert exc.code == 400
    preflight = report['p2_preflight']
    return {
        'frame':query['scene'], 'scene':ds['frames'][query['scene']]['group'],
        'seed':int(query['seed']), 'mode':query['mode'], 'requested':report['requested_objects'],
        'committed':report['synthetic_count'], 'rendered_unique':report['rendered_unique_objects'],
        'label':label, 'committed_by_class':report['committed_by_class'],
        'runtime_s':report['runtime_seconds'], 'per_camera':report['per_camera'],
        'rendered_ids':sorted({row['object_id'] for row in pairs.values()
                               if row['status']=='RENDERED_REVIEW_ONLY'}),
        'p1_rejections':preflight['p1_rejections'], 'ground_rejections':preflight['ground_rejections'],
        'p2_rejections':preflight['rejections'], 'source_rejections':dict(Counter(
             reason.rsplit(': ',1)[-1] for reason in preflight['source_errors'])),
        'eligible_donors':preflight['eligible_donors'], 'errors':report['errors'],
        'point_cloud_sha256':report['points_sha256'],
        'rgb_sha256':{name:row['sha256'] for name,row in report['cameras'].items()},
        'training_ready':report['training_ready'], 'preview':str(case/'before_after.jpg') if changed else None,
    }


def run(args):
    project = args.project.resolve()
    sys.path.insert(0, str(project))
    import app

    ds = app.get_ds('nusc.json')
    bridge = Bridge(app, project, args.bank_dir.resolve(), Path(sys.executable), args.threads)
    server = ThreadingHTTPServer(('127.0.0.1', 0), handler(app, bridge))
    app.PORT = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    base = f'http://127.0.0.1:{app.PORT}'
    summaries = []
    geometries = {}
    if args.class_case or args.mesh_case:
        queries = []
        for label,frame,n,seed in (arg.split(':') for arg in args.class_case or []):
            queries.append({'dataset':'nusc.json','mode':'p1','weather':'none','labels':label,
                            'scene':frame,'k':n,'seed':seed})
        for label,frame,x,y,seed in (arg.split(':') for arg in args.mesh_case or []):
            picks=[{'label':label,'x':float(x),'y':float(y)}]
            queries.append({'dataset':'nusc.json','mode':'manual','weather':'none','labels':'',
                            'scene':frame,'k':'1','seed':seed,'picks':json.dumps(picks)})
    else:
        cases = [(frame, int(n), int(seed)) for frame, n, seed in
                 (value.split(':') for value in args.case)] if args.case else DEFAULT_CASES
        queries = [{'dataset':'nusc.json','mode':'p1','weather':'none','labels':'car',
                    'scene':frame,'k':str(n),'seed':str(seed)} for frame,n,seed in cases]
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    try:
        assert b'p1p2Expected' in request(base, '/', binary=True)
        for query in queries:
            frame,n,seed = query['scene'],int(query['k']),int(query['seed'])
            view = request(base, '/api/play', query)
            result = inspect_case(base, bridge, ds, query, view, out)
            geometries[frame, n, seed] = [box for box in view['boxes'] if box.get('object_id') in result['rendered_ids']]
            summaries.append(result)
            write(out/'summary.json', summaries)
            print(json.dumps(result), flush=True)
        if args.manual:
            paired = [(left,right) for left in geometries for right in geometries
                      if left[0] == right[0] and left[2] != right[2]
                      and geometries[left] and geometries[right]]
            assert paired, 'Manual replay needs two placements on the same real frame'
            left, right = paired[0]
            positions = [geometries[key][0] for key in (left, right)]
            assert (positions[0]['x'], positions[0]['y']) != (positions[1]['x'], positions[1]['y'])
            queries = []
            for seed, box in enumerate(positions, 801):
                picks = [{'x':box['pose_3d']['x'], 'y':box['pose_3d']['y'], 'label':'car'}]
                queries.append({'dataset':'nusc.json', 'mode':'manual', 'weather':'none', 'labels':'car',
                                'scene':left[0], 'k':'1', 'seed':str(seed), 'picks':json.dumps(picks)})
            # Concurrent requests use independent P1 geometries and token-bound camera bytes.
            with ThreadPoolExecutor(2) as pool:
                scenes = list(pool.map(lambda query:request(base,'/api/play',query),queries))
            assert scenes[0]['p1p2_token'] != scenes[1]['p1p2_token']
            results = [inspect_case(base,bridge,ds,q,v,out) for q,v in zip(queries,scenes)]
            assert all(r['committed'] == 1 and r['rendered_unique'] == 1 for r in results), results
            assert results[0]['point_cloud_sha256'] != results[1]['point_cloud_sha256']
            assert results[0]['rgb_sha256'] != results[1]['rgb_sha256']
            summaries.extend(results)
            write(out/'summary.json', summaries)
        if args.require_complete:
            assert {r['requested'] for r in summaries if r['mode']=='p1'} >= {1,3,5,6}
            assert len({r['frame'] for r in summaries if r['mode']=='p1'}) >= 3
            for required in (3,6):
                assert any(r['requested']==r['committed']==r['rendered_unique']==required and not r['errors']
                           for r in summaries if r['mode']=='p1'), f'Missing complete {required}/{required}'
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
        bridge.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', type=Path, required=True)
    parser.add_argument('--bank-dir', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--case', action='append', metavar='FRAME:COUNT:SEED')
    parser.add_argument('--class-case', action='append', metavar='CLASS:FRAME:COUNT:SEED')
    parser.add_argument('--mesh-case', action='append', metavar='MESH:FRAME:X:Y:SEED')
    parser.add_argument('--threads', type=int, default=4)
    parser.add_argument('--manual', action='store_true')
    parser.add_argument('--require-complete', action='store_true')
    run(parser.parse_args())
