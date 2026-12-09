"""Integration test using the group's real P1 and CVAT writer on a synthetic fixture.
No nuScenes, weights or CVAT login required. No files changed in user's project.
Run: <project-python> test_integration.py --project <original-project> --ai-python <camera-ai-python>
"""
from pathlib import Path
from collections import Counter
import argparse, json, math, shutil, sys, tempfile, urllib.request, threading, zipfile, hashlib
import numpy as np
from PIL import Image, ImageDraw
from p1p2 import Bridge,handler,sha,write,read,CAMERAS,clean


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--project',type=Path,required=True);ap.add_argument('--ai-python',type=Path,default=Path(sys.executable));args=ap.parse_args()
    with tempfile.TemporaryDirectory() as t:
        p=Path(t)/'fixture';p.mkdir();
        for f in args.project.resolve().glob('*.py'):shutil.copy2(f,p/f.name)
        shutil.copy2(args.project/'app.html',p/'app.html');(p/'data').mkdir();(p/'runs').mkdir()
        sys.path.insert(0,str(p));import app,core
        import camera_composite_step5_v2 as m
        rng=np.random.default_rng(17);xy=rng.uniform(-50,50,(40000,2));flat=np.column_stack([xy,np.full(len(xy),-1.8),np.ones(len(xy))]).astype('float32')
        box={'x':15.,'y':0.,'z':-1.,'yaw':0.,'length':4.,'width':2.,'height':1.6,'label':'car'}
        # Points inside the exact source cuboid, mostly in upper vehicle body.
        obj=np.column_stack([rng.uniform(13.3,16.7,400),rng.uniform(-.8,.8,400),rng.uniform(-1.5,-.4,400),np.full(400,3.)]).astype('float32');box['n_pts']=len(obj)
        source=np.vstack([flat[~core.in_box(flat,box)],obj]);source.tofile(p/'data'/'source.bin');flat.tofile(p/'data'/'target.bin')
        w,h=640,360;f=540.;camdirs=[60,0,-60,120,180,240];cams={};sourcecams={};masks={}
        for name,deg in zip(CAMERAS,camdirs):
            a=math.radians(deg);c,s=math.cos(a),math.sin(a);cam={'K':[[f,0,w/2],[0,f,h/2],[0,0,1]],'R':[[s,-c,0],[0,0,-1],[c,s,0]],'t':[0,0,0]}
            base=Image.new('RGB',(w,h),(120,135,140));ImageDraw.Draw(base).rectangle((0,h//2,w,h),fill=(95,97,100));dst=p/'data'/('target_'+name+'.png');base.save(dst);cams[name]={**cam,'path':str(dst)}
            src=base.copy();mask=Image.new('L',(w,h));pr=m.project(box,cam,w,h,True)
            if pr:
                # Fixture mask is the convex hull of the projected source cuboid. No real model result claimed.
                from scipy.spatial import ConvexHull
                pts=pr['corners'];poly=[tuple(q) for q in pts[ConvexHull(pts).vertices]];ImageDraw.Draw(src).polygon(poly,fill=(205,55,38));ImageDraw.Draw(mask).polygon(poly,fill=255);masks[name]=mask
            sp=p/'data'/('source_'+name+'.png');src.save(sp);sourcecams[name]={**cam,'path':str(sp)}
        ds={'name':'test-fixture','frames':{'source':{'bin':'source.bin','dim':4,'group':'source-scene','boxes':[box],'cams':sourcecams},'target':{'bin':'target.bin','dim':4,'group':'target-scene','boxes':[],'cams':cams}}}
        write(p/'data'/'nusc.json',ds);bank=p/'bank';bank.mkdir()
        for i,(name,mask) in enumerate(masks.items()):
            folder=bank/f'donor_{i:03d}';(folder/'recommended').mkdir(parents=True);mask.save(folder/'recommended'/'mask_full.png');cam=sourcecams[name]
            write(folder/'report.json',{'qc_status':'REVIEW_REQUIRED','recommended_method':'FIXTURE_MASK','donor_id':'source#0','camera':name,'source_box':box,'camera_calibration':{k:cam[k] for k in ('K','R','t')},'source_image_sha256':sha(Path(cam['path']))})
        import strict_masks, p2_review_masks
        # Danh sách duyệt tạm: không bao giờ ghi vào approved_masks.json thật (test hỏng giữa chừng cũng không sao)
        approval=strict_masks.APPROVAL_FILE=Path(t)/'approved_masks.json'
        write(approval,{'schema':'p2-human-reviewed-masks-v1','approved':[]})
        b=Bridge(app,p,bank,args.ai_python.resolve(),2)
        try:
            name='nusc.json';sel=42
            q={'dataset':[name],'scene':['target'],'mode':['p1'],'weather':['none'],'labels':['car'],'k':['1'],'seed':[str(sel)]}
            v0=b.play(q); r0=b.render(v0['p1p2_token'])
            assert r0['synthetic_count']==0 and not r0['export_review_allowed'] and not any(x['syn'] for x in v0['boxes'])
            print('PASS: empty approval manifest -> zero synthetic objects, export blocked')
            rows=[]
            for folder,r,key in strict_masks.candidates(p,bank):
                r['image_path']=sourcecams[key[1]]['path'];r['roi_xyxy']=m.project(box,sourcecams[key[1]],w,h,True)['roi'];write(folder/'report.json',r)
                rows.append(dict(zip(('donor_id','camera','source_image_sha256','mask_file_sha256'),key)))
            n,errors=p2_review_masks.make(p,bank,p/'review.html');assert n==len(rows)>0 and not errors
            write(approval,{'schema':'p2-human-reviewed-masks-v1','approved':rows})
            # Change a mask hash in the manifest: deny the modified approval.
            broken={**rows[0],'mask_file_sha256':'0'*64};write(approval,{'schema':'p2-human-reviewed-masks-v1','approved':[broken]});assert not strict_masks.allowed_bank(p,bank)
            write(approval,{'schema':'p2-human-reviewed-masks-v1','approved':rows});assert len(strict_masks.allowed_bank(p,bank))==len(rows)
            print('PASS: approval must match donor, camera, exact source and mask bytes; local visual review page created')
            b.mask_ds=None;b.mask_session=None
            v=b.play(q);tok=v['p1p2_token'];snap=b.get(tok)
            assert snap['report'] is not None,'No atomic RGB preview'
            assert v['boxes'] and sum(x['syn'] for x in v['boxes'])==1
            assert not snap['points'].flags.writeable
            r=b.render(tok);print('Render:',r['status'],r.get('errors'),flush=True)
            assert r['export_review_allowed'],r
            assert r['rendered_object_camera_pairs']>=1 and r['rendered_object_camera_pairs']==r['visible_object_camera_pairs']
            assert all(x['method']=='VERIFIED_BANK_FIXTURE_MASK' for x in r['records'] if x['status']=='RENDERED_REVIEW_ONLY')
            assert b.render(tok) is r
            body={k:v[0] for k,v in q.items()};body.update(p1p2_token=tok,kind='cvat')
            try: b.export(body,None); raise AssertionError('Pending visual review exported')
            except ValueError: pass
            b.visual_review(tok,'approve')
            out=b.export(body,None);assert out['files']==['task.zip','annotations.zip','review.json']
            print('PASS: real P1 -> exact pose -> RGB -> original CVAT writer, verified PCD/cuboid/calibration/RGB',flush=True)
            for bad in ({**body,'seed':str(sel+1)}, {**body,'p1p2_token':'bad'}, {**body,'weather':'rain'}):
                try:b.export(bad,None);raise AssertionError('stale export accepted')
                except ValueError:pass
            b.visual_review(tok,'reject')
            try: b.export(body,None); raise AssertionError('Rejected export accepted')
            except ValueError: pass
            try: b.visual_review(tok,'approve'); raise AssertionError('Rejected snapshot reapproved')
            except ValueError: pass
            print('PASS: rejected snapshot cannot be exported or reapproved')
        finally:
            b.close()
if __name__=='__main__':main()
