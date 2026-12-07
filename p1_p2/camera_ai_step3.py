"""P2 pilot: compare GrabCut, SAM2, YOLO-SAM2 and LiDAR-guided SAM2.
Read-only dataset and P1; all outputs are review candidates, not training data.
Run --preflight with the existing venv; full run needs CPU PyTorch + Ultralytics.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def save_json(path, data):
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False), encoding='utf-8')


def area(b):
    return max(0, b[2]-b[0])*max(0, b[3]-b[1])


def iou(a,b):
    inter=area([max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])])
    return float(inter/max(1e-9,area(a)+area(b)-inter))


def inside(p,b,margin=0):
    p=np.asarray(p).reshape(-1,2)
    return (p[:,0]>=b[0]+margin)&(p[:,0]<b[2]-margin)&(p[:,1]>=b[1]+margin)&(p[:,1]<b[3]-margin)


def mask_iou(a,b):
    a,b=a.astype(bool),b.astype(bool)
    union=np.count_nonzero(a|b)
    return float(np.count_nonzero(a&b)/union) if union else None


def load_mask(path, shape):
    if not path.is_file(): return None
    with Image.open(path) as im:
        m=np.array(im.convert('L'))>0
    if m.shape!=shape: raise ValueError(f'Mask dimensions mismatch: {path}')
    return m


def clip_box(b,w,h):
    return [max(0,min(w,int(math.floor(b[0])))),max(0,min(h,int(math.floor(b[1])))),
            max(0,min(w,int(math.ceil(b[2])))),max(0,min(h,int(math.ceil(b[3]))))]


def project_points(pts, cam, w,h):
    q=pts[:,:3].astype(np.float64)@np.asarray(cam['R'],float).T+np.asarray(cam['t'],float)
    ok=np.isfinite(q).all(1)&(q[:,2]>1.0)
    ids=np.flatnonzero(ok)
    a=q[ids]@np.asarray(cam['K'],float).T
    uv=a[:,:2]/a[:,2,None]
    ok=np.isfinite(uv).all(1)&inside(uv,[0,0,w,h])
    return ids[ok],uv[ok],q[ids[ok],2]


def select_spread(points,n=8):
    p=np.unique(np.round(np.asarray(points).reshape(-1,2),1),axis=0)
    if len(p)<=n:return p
    first=int(np.argmin(((p-p.mean(0))**2).sum(1)))
    ix=[first]; d=((p-p[first])**2).sum(1)
    while len(ix)<n:
        j=int(d.argmax());ix.append(j);d=np.minimum(d,((p-p[j])**2).sum(1));d[ix]=-1
    return p[ix]


def lidar_candidates(core,ds,fr,box,cam,roi,w,h):
    pts=core.read_pts(ds,fr)
    obj=core.in_box(pts,box)
    # Exclude the near-ground strip, where cuboids often contain road points.
    bottom=box['z']-box['height']/2
    above=pts[:,2]>bottom+min(.15,.1*box['height'])
    # Do not use points also assigned to another annotated object.
    ambiguous=np.zeros(len(pts),bool)
    candidate=np.flatnonzero(obj)
    for b in fr['boxes']:
        if b is box: continue
        ambiguous[candidate]|=core.in_box(pts[candidate],b)
    ids,uv,z=project_points(pts,cam,w,h)
    # Sparse camera-space z buffer, only a heuristic for visibility.
    cell=4; nw=(w+cell-1)//cell; nh=(h+cell-1)//cell
    xy=np.floor(uv/cell).astype(int)
    zmin=np.full((nh,nw),np.inf,dtype=np.float32)
    np.minimum.at(zmin,(xy[:,1],xy[:,0]),z.astype(np.float32))
    # 3x3 adjacent coarse cells: reject points with a nearby closer return.
    near=cv2.erode(zmin,np.ones((3,3),np.uint8))
    nearz=near[xy[:,1],xy[:,0]]
    visible=z<=nearz+np.maximum(.45,.025*z)
    pad=max(1,min(4,int(.03*min(roi[2]-roi[0],roi[3]-roi[1]))))
    keep=obj[ids]&above[ids]&~ambiguous[ids]&visible&inside(uv,roi,pad)
    return uv[keep],{'points_in_3d_box':int(obj.sum()),'projected_in_image':int(obj[ids].sum()),'conservative_candidates':int(keep.sum()),'visibility':'Approximate sparse z-buffer; not a verified camera visibility mask.'}


def negative_points(roi,crop):
    x1,y1,x2,y2=roi; a,b,c,d=crop
    gap=max(4,int(.12*min(x2-x1,y2-y1)))
    p=np.array([[x1-gap,(y1+y2)/2],[x2+gap,(y1+y2)/2],[(x1+x2)/2,y1-gap],[(x1+x2)/2,y2+gap]],float)
    return p[inside(p,crop,2)&~inside(p,roi)]


def choose_detection(dets,roi,pts,label):
    # Mapping is explicit; unsupported classes never silently map to car.
    accepted={'car':{'car'},'truck':{'truck'},'bus':{'bus'},'pedestrian':{'person'},'person':{'person'},'motorcycle':{'motorcycle'},'bicycle':{'bicycle'}}.get(label,set())
    ranked=[]
    for d in dets:
        if d['class'] not in accepted:continue
        ov=iou(d['box'],roi)
        cov=float(inside(pts,d['box']).mean()) if len(pts) else None
        # Require spatial match; confidence alone does not identify the donor.
        if ov<.25 or (cov is not None and cov<.35):continue
        score=.65*ov+.15*d['confidence']+.20*(cov if cov is not None else ov)
        ranked.append((score,dict(d,roi_iou=ov,lidar_coverage=cov)))
    ranked.sort(key=lambda t:t[0],reverse=True)
    if not ranked:return None,'NO_COMPATIBLE_DETECTION'
    if len(ranked)>1 and ranked[0][0]-ranked[1][0]<.07:return None,'AMBIGUOUS_DETECTIONS'
    return ranked[0][1],'MATCHED'


def box_local(b,crop):return [b[0]-crop[0],b[1]-crop[1],b[2]-crop[0],b[3]-crop[1]]


def mask_metrics(m,ref,roi,points):
    n=int(m.sum()); ys,xs=np.nonzero(m)
    box=[int(xs.min()),int(ys.min()),int(xs.max()+1),int(ys.max()+1)] if n else None
    a,b,c,d=roi
    inside_n=int(m[b:d,a:c].sum())
    support=None
    if len(points):
        xy=np.floor(points).astype(int); support=float(m[xy[:,1],xy[:,0]].mean())
    return {'foreground_pixels':n,'mask_bbox_xyxy':box,'fraction_outside_projected_roi':float((n-inside_n)/n) if n else None,'lidar_candidate_coverage':support,'iou_vs_manual_reference':mask_iou(m,ref) if ref is not None else None}


def overlay(rgb,m):
    out=rgb.copy();out[m]=(rgb[m]*.67+np.array([20,240,90])*.33).astype(np.uint8)
    cs,_=cv2.findContours(m.astype(np.uint8),cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(out,cs,-1,(15,255,90),1)
    return out


def panel_sheet(rgb,crop,roi,positive,negative,methods,out,ref=None,det=None):
    a,b,c,d=crop; img=rgb[b:d,a:c]; diag=img.copy()
    def rect(box,color):
        r=box_local(box,crop);cv2.rectangle(diag,tuple(r[:2]),tuple(r[2:]),color,1)
    rect(roi,(255,150,40))
    if det:rect(det['box'],(65,170,255))
    for ps,color in [(positive,(0,255,80)),(negative,(255,55,55))]:
        for x,y in ps:cv2.circle(diag,(round(x-a),round(y-b)),2,color,-1)
    panels=[('RGB source',img),('Prompts: orange 3D / blue YOLO',diag)]
    for name,m in methods.items():panels.append((name,overlay(img,m[b:d,a:c])))
    if ref is not None:panels.append(('Manual reference (not independent GT)',overlay(img,ref[b:d,a:c])))
    pw=480; ph=max(80,round(pw*img.shape[0]/img.shape[1]));cols=2
    rows=math.ceil(len(panels)/cols)
    sheet=Image.new('RGB',(cols*(pw+12)+12,rows*(ph+38)+46),(20,27,34));dr=ImageDraw.Draw(sheet)
    dr.text((12,10),'P2 donor segmentation | REVIEW ONLY | no RGB insertion',fill='white')
    for i,(title,arr) in enumerate(panels):
        x=12+(i%cols)*(pw+12);y=36+(i//cols)*(ph+38)
        dr.text((x,y),title,fill='white');sheet.paste(Image.fromarray(arr).resize((pw,ph),Image.Resampling.NEAREST),(x,y+24))
    sheet.save(out/'comparison.png')
    Image.fromarray(diag).save(out/'prompts.png')


def save_method(out,name,rgb,m,metrics):
    folder=out/name;folder.mkdir(exist_ok=True)
    Image.fromarray(m.astype(np.uint8)*255).save(folder/'mask_full.png')
    box=metrics['mask_bbox_xyxy']
    if box:
        a,b,c,d=box;rgba=np.dstack((rgb[b:d,a:c],m[b:d,a:c].astype(np.uint8)*255));rgba[rgba[:,:,3]==0,:3]=0
        Image.fromarray(rgba).save(folder/'donor_rgba.png')


def check_report(rp,donor,camera,image,shape):
    r=read_json(rp)
    if r.get('donor_id')!=donor or r.get('camera')!=camera:raise ValueError(f'Stale mask report (donor/camera mismatch): {rp}')
    if Path(r['source_image']).resolve()!=image.resolve() or r.get('image_size')!=[shape[1],shape[0]]:raise ValueError(f'Stale mask report (source image mismatch): {rp}')
    return r


def run(args):
    project=args.project.resolve();sys.path.insert(0,str(project))
    import core
    probe=read_json(project/'outputs'/'camera_probe'/'report.json')
    donor=probe['donor_id'];fid,idx=donor.rsplit('#',1)
    ds=core.load_ds(project/'data'/'nusc.json');fr=ds['frames'][fid];box=fr['boxes'][int(idx)];camera=args.camera
    if box['label']!=probe['source_box']['label']:raise ValueError('Donor class mismatch')
    for key in ('x','y','z','yaw','width','length','height'):
        if not math.isclose(box[key],probe['source_box'][key],abs_tol=1e-5):raise ValueError('Source cuboid differs from Step 1 report')
    row=probe['source_cameras'][camera];cam=fr['cams'][camera]
    if row['status']!='projected_roi':raise ValueError('Source camera has no projected ROI')
    path=Path(cam['path']);path=path if path.is_absolute() else project/path
    if path.resolve()!=Path(row['image_path']).resolve():raise ValueError('Camera source path differs from Step 1 report')
    with Image.open(path) as im:rgb=np.array(im.convert('RGB'))
    h,w=rgb.shape[:2];roi=list(map(int,row['roi_xyxy']))
    if row.get('image_size')!=[w,h] or roi!=clip_box(roi,w,h) or min(roi[2]-roi[0],roi[3]-roi[1])<12:raise ValueError('Invalid or tiny source ROI')
    pad=max(24,round(.55*max(roi[2]-roi[0],roi[3]-roi[1])))
    crop=clip_box([roi[0]-pad,roi[1]-pad,roi[2]+pad,roi[3]+pad],w,h)
    a,b,c,d=crop;roi_local=box_local(roi,crop)
    pts,projection=lidar_candidates(core,ds,fr,box,cam,roi,w,h)
    positive=select_spread(pts,8);negative=negative_points(roi,crop)
    old=project/'outputs'/'camera_mask_step2';edited=project/'outputs'/'camera_mask_step2_refined'
    refs={}
    for name,folder in [('A_GrabCut',old),('manual',edited)]:
        if (folder/'mask_report.json').is_file():
            check_report(folder/'mask_report.json',donor,camera,path,(h,w))
            refs[name]=load_mask(folder/'donor_mask_full.png',(h,w))
    ref=refs.get('manual');baseline=refs.get('A_GrabCut')
    out=project/'outputs'/'camera_ai_step3'/datetime.now().strftime('%Y%m%d_%H%M%S_%f');out.mkdir(parents=True)
    meta={'stage':'P2_donor_segmentation_preflight' if args.preflight else 'P2_donor_segmentation_comparison','donor_id':donor,'camera':camera,'class':box['label'],'source_image':str(path),'source_image_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'roi_xyxy':roi,'crop_xyxy':crop,'projection':projection,'positive_candidates_xy':positive.tolist(),'negative_prompts_xy':negative.tolist(),'reference':'Human-edited GrabCut mask; not independent ground truth' if ref is not None else None,'training_ready':False,'qc_status':'PENDING_HUMAN_QC','methods':{},'limitations':['Sparse camera z-buffer and cuboid membership do not prove visibility or point identity.','No target compositing or camera occlusion handling yet.','One donor is not a benchmark.']}
    methods={}
    if baseline is not None:
        methods['A_GrabCut']=baseline;meta['methods']['A_GrabCut']=dict(mask_metrics(baseline,ref,roi,pts),status='EXISTING_BASELINE',inference_seconds=None)
    if args.preflight:
        panel_sheet(rgb,crop,roi,positive,negative,methods,out,ref)
        save_json(out/'report.json',meta)
        print(f'PRECHECK OK | Donor: {donor} | {camera} | {projection} | Positive prompts: {len(positive)}',flush=True)
        print(f'Output: {out}');return
    # All model downloads/configs are directed to a separate E: folder.
    model_dir=project.parent/'models'/'camera_ai';model_dir.mkdir(parents=True,exist_ok=True)
    os.environ.setdefault('YOLO_CONFIG_DIR',str(model_dir/'ultralytics_config'))
    os.environ.setdefault('TORCH_HOME',str(model_dir/'torch_cache'))
    os.chdir(model_dir)
    import torch
    import ultralytics
    from ultralytics import YOLO, SAM
    torch.set_num_threads(args.threads)
    torch.manual_seed(42);cv2.setNumThreads(max(1,min(args.threads,4)))
    meta['versions']={'python':sys.version.split()[0],'torch':torch.__version__,'ultralytics':ultralytics.__version__,'numpy':np.__version__,'opencv':cv2.__version__}
    meta['models']={'yolo':args.yolo,'sam':args.sam,'device':'cpu','threads':args.threads,'detector_imgsz':640,'sam_imgsz':1024}
    bgr=np.ascontiguousarray(rgb[b:d,a:c,::-1]);ch,cw=bgr.shape[:2]
    print('Loading YOLO (first run downloads official weights)...',flush=True)
    yolo=YOLO(args.yolo);t=time.perf_counter()
    result=yolo.predict(bgr,device='cpu',imgsz=640,conf=.15,verbose=False,save=False)[0];meta['yolo_inference_seconds']=round(time.perf_counter()-t,3)
    dets=[]
    if result.boxes is not None:
        for xy,cl,conf in zip(result.boxes.xyxy.cpu().numpy(),result.boxes.cls.cpu().numpy(),result.boxes.conf.cpu().numpy()):
            bb=clip_box([xy[0]+a,xy[1]+b,xy[2]+a,xy[3]+b],w,h)
            if area(bb):dets.append({'class':str(result.names[int(cl)]),'confidence':float(conf),'box':bb})
    det,match=choose_detection(dets,roi,pts,box['label']);meta.update(yolo_match_status=match,yolo_selected=det,yolo_detections=dets)
    print(f'YOLO: {match} | LiDAR candidates: {len(pts)}',flush=True)
    del yolo,result
    print('Loading SAM2.1 Tiny (first run downloads official weights)...',flush=True)
    sam=SAM(args.sam)
    def segment(name,prompt_box,prompts=None,labels=None):
        t=time.perf_counter()
        kwargs={'bboxes':[box_local(prompt_box,crop)],'device':'cpu','imgsz':1024,'verbose':False,'save':False,'conf':.01}
        if prompts is not None:
            kwargs.update(points=[(prompts-np.array([a,b])).tolist()],labels=[labels])
        print(f'Running {name}...',flush=True)
        # Single object; use only single-mask prediction. Never select by human reference.
        res=sam.predict(source=bgr,**kwargs)[0]
        if res.masks is None or len(res.masks.data)!=1:
            meta['methods'][name]={'status':'NO_SINGLE_MASK','inference_seconds':round(time.perf_counter()-t,3)};return
        mask=res.masks.data[0].detach().cpu().numpy()
        if mask.shape!=(ch,cw):raise RuntimeError(f'SAM returned mask {mask.shape}, expected {(ch,cw)}; refusing to guess resize.')
        full=np.zeros((h,w),bool);full[b:d,a:c]=mask>.5
        metrics=mask_metrics(full,ref,roi,pts)
        warnings=[]
        if not metrics['foreground_pixels']:warnings.append('empty_mask')
        if metrics['fraction_outside_projected_roi'] is not None and metrics['fraction_outside_projected_roi']>.15:warnings.append('mask_extends_beyond_roi')
        if metrics['lidar_candidate_coverage'] is not None and metrics['lidar_candidate_coverage']<.65:warnings.append('low_lidar_support')
        if match=='AMBIGUOUS_DETECTIONS':warnings.append('ambiguous_yolo_match')
        meta['methods'][name]=dict(metrics,status='REVIEW_REQUIRED',warnings=warnings,inference_seconds=round(time.perf_counter()-t,3),prompt_box_xyxy=prompt_box)
        methods[name]=full;save_method(out,name,rgb,full,metrics)
    segment('B_SAM_cuboid',roi)
    if det:segment('C_YOLO_SAM',det['box'])
    else:meta['methods']['C_YOLO_SAM']={'status':'SKIPPED_'+match}
    # Use matching detector to restrict positive prompts; do not turn its misses into negatives.
    pos=select_spread(pts[inside(pts,det['box'],1)] if det else pts,8)
    if len(pos)>=2:
        # Union keeps complete cuboid extent; constrain it to the common crop.
        bb=[min(roi[0],det['box'][0]),min(roi[1],det['box'][1]),max(roi[2],det['box'][2]),max(roi[3],det['box'][3])] if det else roi
        neg=negative[~inside(negative,bb)]
        prompts=np.vstack([pos,neg]);labels=[1]*len(pos)+[0]*len(neg)
        name='D_LiDAR_YOLO_SAM' if det else 'D_fallback_LiDAR_SAM'
        segment(name,bb,prompts,labels)
        meta['guided_prompts']={'positive_xy':pos.tolist(),'negative_xy':neg.tolist(),'used_yolo':bool(det)}
        positive,negative=pos,neg
    else:meta['methods']['D_guided']={'status':'SKIPPED_INSUFFICIENT_CONSERVATIVE_POINTS','positive_count':len(pos)}
    panel_sheet(rgb,crop,roi,positive,negative,methods,out,ref,det)
    save_json(out/'report.json',meta)
    for name,m in meta['methods'].items():print(f'{name}: {m.get("status")} | IoU vs manual: {m.get("iou_vs_manual_reference")} | seconds: {m.get("inference_seconds")}')
    print('All candidates require human QC. No dataset or P1 files changed.')
    print('Output: '+str(out),flush=True)


def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--project',type=Path,required=True);ap.add_argument('--camera',default='CAM_FRONT_RIGHT');ap.add_argument('--preflight',action='store_true');ap.add_argument('--threads',type=int,default=4);ap.add_argument('--yolo',default='yolo26n.pt');ap.add_argument('--sam',default='sam2.1_t.pt');args=ap.parse_args()
    if not 1<=args.threads<=12:ap.error('--threads must be 1..12')
    run(args)

if __name__=='__main__':main()
