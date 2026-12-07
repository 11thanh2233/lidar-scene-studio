"""Replay the Phase 1 real-data matrix against an already running local server."""
import argparse
import io
import json
from pathlib import Path
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import build_opener, ProxyHandler

import numpy as np
from PIL import Image

CAMERAS = frozenset(('CAM_FRONT_LEFT','CAM_FRONT','CAM_FRONT_RIGHT','CAM_BACK_LEFT','CAM_BACK','CAM_BACK_RIGHT'))


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--baseline',type=Path,required=True)
    ap.add_argument('--base',default='http://127.0.0.1:8934')
    ap.add_argument('--resume',action='store_true')
    args=ap.parse_args()
    old=json.loads(args.baseline.read_text(encoding='utf-8'))
    out=args.baseline.parent
    preview=out/'previews'
    preview.mkdir(exist_ok=True)
    api=build_opener(ProxyHandler({}))

    def get(path,**query):
        try:
            with api.open(args.base+path+('?' + urlencode(query) if query else ''),timeout=240) as response:
                assert response.status==200
                return response.read()
        except HTTPError as exc:
            raise RuntimeError(f'{path}: HTTP {exc.code} {exc.read().decode("utf-8",errors="replace")}') from exc

    fields=('object_id','donor_id','rgb_donor_id','source_observation_id','class','camera','status','reason',
            'roi_xyxy','source_camera','source_review','point_mask_coverage','mask_pixels','full_mask_pixels',
            'corner_rmse_px','view_delta_deg','target_wheel_contact','visibility_status','occlusion_fraction',
            'real_occluded_pixels','synthetic_occluded_pixels')
    output=out/'after.json'
    results=json.loads(output.read_text(encoding='utf-8')) if args.resume and output.exists() else []
    identity=('scene','frame','frame_id','label','k','seed','policy')
    complete={tuple(r[k] for k in identity) for r in results}
    saved={(r['label'],r['scene'],im['camera']) for r in results for im in r['images'] if 'artifact' in im}
    extra=[dict(row,seed=42) for row in old if row['policy']=='strict' and row['k']==3 and row['seed']!=42]
    for case in old+extra:
        key={k:case[k] for k in identity}
        if tuple(key.values()) in complete:
            continue
        query=dict(dataset='nusc.json',mode='p1',weather='none',scene=case['frame_id'],labels=case['label'],
                   k=case['k'],seed=case['seed'],p2_policy=case['policy'])
        start=time.monotonic()
        view=json.loads(get('/api/play',**query))
        token=view['p1p2_token']
        report=json.loads(get('/api/p1p2/render',token=token))
        assert report['status']!='P2_ERROR',report['errors']
        assert report['frame_id']==case['frame_id']
        syn={b['object_id']:b for b in view['boxes'] if b['syn']}
        rows=report['records']
        assert set((x['object_id'],x['camera']) for x in rows)=={(i,c) for i in syn for c in CAMERAS}
        assert len(rows)==len(syn)*len(CAMERAS)==report['synthetic_count']*len(CAMERAS)
        renders={}
        for row in rows:
            i=row['object_id'];b=syn[i]
            assert row['class']==case['label'] and row['donor_id']==b['donor_id']
            assert all(row['box'][k]==v for k,v in b['pose_3d'].items())
            if row.get('reason'):
                assert row['status']=='NOT_RENDERED',row['status']
            if row['status']=='RENDERED_REVIEW_ONLY':
                assert row['mask_pixels']>0 and row['point_mask_coverage']>=.85
                assert row['full_mask_pixels']>=row['mask_pixels']
                contact=row['target_wheel_contact']
                assert -.04-1e-9<=contact['min_gap_m']<=contact['max_gap_m']<=.04+1e-9
                renders.setdefault(row['camera'],[]).append(i)
        count=len({i for ids in renders.values() for i in ids})
        assert count==report['rendered_unique_objects']
        assert case['policy']!='strict' or count==len(syn)
        if case['policy']=='preserve':
            assert len(syn)==case['lidar']==6
            assert sorted(b['donor'] for b in report['boxes'] if b.get('synthetic'))==sorted(b['donor'] for b in case['boxes'])
        images=[]
        for camera in renders:
            op={'token':token,'camera':camera}
            before=get('/api/p1p2/rgb',**op,kind='original')
            after=get('/api/p1p2/rgb',**op,kind='after')
            with Image.open(io.BytesIO(before)) as a,Image.open(io.BytesIO(after)) as b:
                assert a.size==b.size
                changed=int(np.any(np.asarray(a.convert('RGB'))!=np.asarray(b.convert('RGB')),axis=2).sum())
            assert changed>0
            img=dict(camera=camera,changed_pixels=changed)
            artifact=(case['label'],case['scene'],camera)
            if artifact not in saved:
                stem='_'.join(artifact)+f"_k{case['k']}_s{case['seed']}"
                (preview/(stem+'_before.jpg')).write_bytes(before)
                (preview/(stem+'_after.png')).write_bytes(after)
                img['artifact']=stem
                saved.add(artifact)
            images.append(img)
        row=dict(**key,lidar=len(syn),rgb=count,status=report['status'],
                 runtime_s=round(time.monotonic()-start,3),server_runtime_s=report.get('runtime_seconds'),
                 review_export_allowed=report['export_review_allowed'],errors=report['errors'],preflight=report.get('p2_preflight'),
                 records=[{k:q[k] for k in fields if k in q} for q in rows],images=images,
                 boxes=[b for b in report['boxes'] if b.get('synthetic')])
        results.append(row)
        (out/'after.json').write_text(json.dumps(results,indent=2),encoding='utf-8')
        print({**key,'lidar':len(syn),'rgb':count,'seconds':row['runtime_s'],'cameras':list(renders)},flush=True)


if __name__=='__main__':
    main()
