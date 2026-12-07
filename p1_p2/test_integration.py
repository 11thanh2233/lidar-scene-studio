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
        b=Bridge(app,p,bank,args.ai_python.resolve(),2)
        try:
            name='nusc.json';sel=42
            q={'dataset':[name],'scene':['target'],'mode':['p1'],'weather':['none'],'labels':['car'],'k':['1'],'seed':[str(sel)]}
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
            out=b.export(body,None);assert out['files']==['task.zip','annotations.zip','review.json']
            print('PASS: real P1 -> exact pose -> RGB -> original CVAT writer, verified PCD/cuboid/calibration/RGB',flush=True)
            for bad in ({**body,'seed':str(sel+1)}, {**body,'p1p2_token':'bad'}, {**body,'weather':'rain'}):
                try:b.export(bad,None);raise AssertionError('stale export accepted')
                except ValueError:pass
            # Verify reroll and multi-car support using the original P1 placement loop.
            prev=[x for x in snap['boxes'] if x.get('synthetic')]
            vnew=b.play({**q,'seed':['43']});tnew=vnew['p1p2_token'];rnew=b.render(tnew)
            assert tnew!=tok and rnew['export_review_allowed'] and rnew['synthetic_count']==1,rnew
            assert [x for x in b.get(tnew)['boxes'] if x.get('synthetic')]!=prev,'Reroll did not change fixture pose'
            print('PASS: new seed -> new 3D pose + matching RGB snapshot',flush=True)
            vm=b.play({**q,'k':['3'],'seed':['44']});tm=vm['p1p2_token'];rm=b.render(tm)
            assert rm['requested_objects']==3 and rm['synthetic_count']==3 and rm['export_review_allowed'],(rm['status'],rm.get('p2_preflight'),rm['errors'])
            assert len({x['index'] for x in rm['records'] if x['status']=='RENDERED_REVIEW_ONLY'})==3
            assert rm['rendered_object_camera_pairs']==rm['visible_object_camera_pairs']
            assert rm['p2_preflight']['eligible_donors']==1 and rm['p2_preflight']['bank_entries']>=30
            syn=[x for x in b.get(tm)['boxes'] if x.get('synthetic')]
            assert len(syn)==3 and len({(x['x'],x['y']) for x in syn})==3
            print('PASS: 3 cars from one verified donor, distinct P1 poses; all RGB pairs rendered',flush=True)
            # Multi-object export reuses exact clean RGB (never the overlay).
            bm={**body,'seed':'44','k':'3','p1p2_token':tm};om=b.export(bm,None)
            with zipfile.ZipFile(b.export_root/tm/'task.zip') as z:
                for n,c in rm['cameras'].items():
                    if not c['changed']:continue
                    assert c['overlay_sha256']!=c['sha256']
                    members=[x for x in z.namelist() if x.startswith('related_images/') and x.endswith('_'+n+'.png')]
                    assert len(members)==1 and hashlib.sha256(z.read(members[0])).hexdigest()==c['sha256']
            print('PASS: projected 12-edge overlay separate; multi-car CVAT ZIP contains clean RGB',flush=True)
            # Exercise actual failed rendering with unsupported simulated weather.
            q2={**q,'weather':['rain']};v2=b.play(q2);tok2=v2['p1p2_token'];r2=b.render(tok2);assert not r2['export_review_allowed'];print('PASS: weather/missing RGB and stale-parameter export blocked',flush=True)
            # Mock only the CVAT network upload, verifying the original uploader call contract.
            app.cvat_auth=lambda cookie:{'fixture':True};app.cvat_upload=lambda auth,name,labels,path: 123 if (path/'task.zip').is_file() and labels==['car'] else None
            push=b.export({**body,'kind':'cvat_push'},'fixture');assert push['url'].endswith('/tasks/123')
            print('PASS: existing CVAT upload entry point (mock network)',flush=True)
            # HTTP routes with the original UI and correct binary image response.
            from http.server import ThreadingHTTPServer
            srv=ThreadingHTTPServer(('127.0.0.1',0),handler(app,b));app.PORT=srv.server_address[1];th=threading.Thread(target=srv.serve_forever,daemon=True);th.start();url=f'http://127.0.0.1:{app.PORT}'
            try:
                with urllib.request.urlopen(url) as rr:html=rr.read().decode();assert 'p1p2-panel' in html and 'id="p-p2"' not in html
                cn=next(n for n,c in rm['cameras'].items() if c['changed']);
                with urllib.request.urlopen(url+f'/api/p1p2/rgb?token={tm}&camera={cn}&kind=after') as rr:assert hashlib.sha256(rr.read()).hexdigest()==rm['cameras'][cn]['sha256']
                with urllib.request.urlopen(url+f'/api/p1p2/rgb?token={tm}&camera={cn}&kind=overlay') as rr:assert hashlib.sha256(rr.read()).hexdigest()==rm['cameras'][cn]['overlay_sha256']
                with urllib.request.urlopen(url+out['file_base']+'/task.zip') as rr:assert rr.read()[:4]==b'PK\x03\x04'
                print('PASS: HTTP UI, RGB preview and exported ZIP',flush=True)
            finally:srv.shutdown();srv.server_close();th.join()
            # Force a 2/3 first pass to exercise same-frame top-up with the
            # actual original P1 place/fit in the second pass. No new frame or
            # seed and no relocation of the first two accepted boxes.
            original_place=app.insert.place_p1;attempts=[0];kept=[]
            def delayed_third(d,scene,boxes,g,rng,why):
                attempts[0]+=1
                syn=[x for x in boxes if x.get('synthetic')]
                if len(syn)==2 and attempts[0]<=30:
                    if not kept:kept.extend([{k:x[k] for k in ('x','y','z','yaw','donor')} for x in syn])
                    why['TEST_DELAY_THIRD']+=1;return None
                return original_place(d,scene,boxes,g,rng,why)
            app.insert.place_p1=delayed_third
            try:
                vv=b.play({**q,'k':['3'],'seed':['44']});rt=b.render(vv['p1p2_token'])
                assert rt['synthetic_count']==3 and rt['export_review_allowed'] and kept
                ss=rt['p2_preflight']['search'];assert ss['phases'][0]['total_objects']==2 and ss['phases'][1]['total_objects']==3,ss
                final=[x for x in rt['boxes'] if x.get('synthetic')]
                assert [{k:x[k] for k in ('x','y','z','yaw','donor')} for x in final[:2]]==kept
                assert all('p2_ground' in x for x in final)
                print('PASS: forced first-pass 2/3 -> same-frame top-up 3/3; first two exact poses kept',flush=True)
            finally:app.insert.place_p1=original_place
            # Request six cars: count is a maximum, every accepted car must have RGB.
            vs=b.play({**q,'k':['6'],'seed':['45']});rs=b.render(vs['p1p2_token'])
            assert rs['requested_objects']==6 and 1<=rs['synthetic_count']<=6 and rs['export_review_allowed'],(rs['status'],rs['errors'])
            assert len({x['index'] for x in rs['records'] if x['status']=='RENDERED_REVIEW_ONLY'})==rs['synthetic_count']
            assert rs['synthetic_count']==6 or rs.get('placement_note')
            print(f"PASS: requested 6 cars, inserted {rs['synthetic_count']}, complete RGB for all accepted cars",flush=True)
            # No donor from another scene: cannot silently fall back to 3D-only.
            vz=b.play({**q,'scene':['source'],'k':['3'],'seed':['46']});rz=b.render(vz['p1p2_token'])
            assert rz['status']=='NO_P1_INSERTION' and rz['synthetic_count']==0 and not rz['export_review_allowed'] and rz.get('placement_note')
            assert not any(x['syn'] for x in vz['boxes'])
            print('PASS: no compatible donor -> 0/3 and blocked export (no 3D-only fallback)',flush=True)
            # Exercise the new donor path with NO saved masks. Stub only the
            # model mask output, not P1 geometry, calibration or RGB checks.
            import p2_render as render
            orig_get=render.Masks.get;calls=[]
            def fixture_get(self,core,ds,fr,box,donor,camname,cam,path,image,roi):
                key=(donor,camname)
                if key in self.memo:return self.memo[key]
                assert donor=='source#0' and camname in masks
                mask=np.array(masks[camname])>0;assert mask.shape==image.shape[:2]
                calls.append(key)
                result=(mask,{'method':'LIVE_FIXTURE_MASK','source_image_sha256':sha(Path(path)),'mask_sha256':render.array_hash(mask)})
                self.memo[key]=result;return result
            empty=p/'empty_bank';empty.mkdir();b.bank=empty;b.mask_ds=None;b.mask_session=None
            render.Masks.get=fixture_get
            try:
                vf=b.play({**q,'k':['5'],'seed':['45']});rf=b.render(vf['p1p2_token'])
                assert rf['requested_objects']==rf['synthetic_count']==5 and rf['export_review_allowed'],(rf['status'],rf.get('p2_preflight'),rf['errors'])
                assert rf['p2_preflight']['live_candidates']==1 and rf['p2_preflight']['counts']['new_mask_attempts']>=1
                assert len({x['index'] for x in rf['records'] if x['status']=='RENDERED_REVIEW_ONLY'})==5
                assert all(x['method']=='LIVE_FIXTURE_MASK' for x in rf['records'] if x['status']=='RENDERED_REVIEW_ONLY')
                assert calls
                first_calls=len(calls)
                vf2=b.play({**q,'k':['5'],'seed':['45']});rf2=b.render(vf2['p1p2_token'])
                assert rf2['synthetic_count']==5 and rf2['export_review_allowed'] and len(calls)==first_calls
                assert rf2['p2_preflight']['counts'].get('new_mask_attempts',0)==0
                print('PASS: requested 5, inserted 5, all RGB from P1 bank with no saved masks (mock mask inference); cache reuse avoids new inference',flush=True)
                # A failed mask provider must never result in phantom 3D cars.
                def reject(*a,**kw):raise ValueError('FIXTURE_MASK_REJECTED')
                render.Masks.get=reject;b.mask_ds=None;b.mask_session=None
                fail=b.play({**q,'k':['1'],'seed':['45']});rr=b.render(fail['p1p2_token'])
                assert rr['synthetic_count']==0 and not rr['export_review_allowed'] and rr['p2_preflight']['source_view_failures']
                print('PASS: failed new-mask inference -> rejected P1 candidate, no mismatched export',flush=True)
            finally:render.Masks.get=orig_get
        finally:b.close()
    print('ALL INTEGRATION TESTS PASSED (synthetic fixture, not real AI/nuScenes/CVAT server)',flush=True)
if __name__=='__main__':main()
