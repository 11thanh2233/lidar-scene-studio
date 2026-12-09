"""P2 single-camera RGB+LiDAR insertion pilot, review only, no training export.
Uses the exact Step 4 donor and original P1 rotate/fit, never modifies P1 or data.
No additional models required. Depth and road checks are conservative approximations.
"""
from __future__ import annotations
import argparse, hashlib, json, math, sys, time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
import numpy as np
import cv2
from PIL import Image, ImageDraw

SIGNS=np.array([[x,y,z] for x in (1,-1) for y in (1,-1) for z in (-1,1)],float)/2
EDGES=[(i,i^bit) for i in range(8) for bit in (1,2,4) if i<(i^bit)]
NEAR_PLANE_M = 1.

def dump(path, x):
    path.write_text(json.dumps(x,indent=2,ensure_ascii=False,default=lambda v:v.item() if isinstance(v,np.generic) else v.tolist()),encoding='utf-8')

def sha(path):
    with path.open('rb') as f:return hashlib.sha256(f.read()).hexdigest()

def box_R(box):
    """Như core.box_R: R = Rz(yaw)·Ry(pitch)·Rx(roll); pitch/roll chỉ có khi xe nghiêng theo dốc."""
    cy,sy=math.cos(box['yaw']),math.sin(box['yaw'])
    cp,sp=math.cos(box.get('pitch',0.)),math.sin(box.get('pitch',0.))
    cr,sr=math.cos(box.get('roll',0.)),math.sin(box.get('roll',0.))
    return np.array([[cy,-sy,0],[sy,cy,0],[0,0,1]])@np.array([[cp,0,sp],[0,1,0],[-sp,0,cp]])@np.array([[1,0,0],[0,cr,-sr],[0,sr,cr]])

def xyz(box):
    return SIGNS*[box['length'],box['width'],box['height']] @ box_R(box).T + [box['x'],box['y'],box['z']]

def camera_xyz(p,cam):
    return np.asarray(p)[:,:3]@np.asarray(cam['R']).T+np.asarray(cam['t'])

def uv(q,cam):
    t=q@np.asarray(cam['K']).T
    return t[:,:2]/t[:,2,None]

def near_intersection(a, b):
    """Intersect an edge that straddles the camera's positive near plane."""
    point = a + (b - a) * ((NEAR_PLANE_M - a[2]) / (b[2] - a[2]))
    point[2] = NEAR_PLANE_M
    return point

def project(box,cam,w,h,full=False):
    q=camera_xyz(xyz(box),cam)
    if not np.isfinite(q).all():return None
    if full and np.min(q[:,2])<=NEAR_PLANE_M:return None
    vertices=[a for a in q if a[2]>=NEAR_PLANE_M]
    for i,j in EDGES:
        a,b=q[i],q[j]
        if (a[2]>=NEAR_PLANE_M)!=(b[2]>=NEAR_PLANE_M):vertices.append(near_intersection(a,b))
    if not vertices:return None
    p=uv(np.asarray(vertices),cam)
    lo,hi=p.min(0),p.max(0)
    if full and (np.any(lo<10) or hi[0]>w-10 or hi[1]>h-10):return None
    r=[max(0,int(np.floor(lo[0]))),max(0,int(np.floor(lo[1]))),min(w,int(np.ceil(hi[0]))),min(h,int(np.ceil(hi[1])))]
    if r[2]<=r[0] or r[3]<=r[1]:return None
    return {'roi':r,'corners':uv(q,cam) if full else None,'zmin':float(np.min(q[:,2])),'zmax':float(np.max(q[:,2]))}

def view(box,cam):
    center=-np.asarray(cam['R']).T@np.asarray(cam['t'])
    return math.atan2(center[1]-box['y'],center[0]-box['x'])-box['yaw']

def angdiff(a,b):return abs(math.degrees((a-b+math.pi)%(2*math.pi)-math.pi))

def affine(src,dst):
    # Fit corresponding projected 3D corners, not a bounding box stretched arbitrarily.
    X=np.c_[src,np.ones(len(src))]; A=np.linalg.lstsq(X,dst,rcond=None)[0].T
    err=np.linalg.norm(X@A.T-dst,axis=1)
    singular=np.linalg.svd(A[:,:2],compute_uv=False)
    return A,float(np.sqrt(np.mean(err**2))),singular

def area(r):return max(0,r[2]-r[0])*max(0,r[3]-r[1])
def intersect(a,b):return area([max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])])
def mask_box(mask):
    yy,xx=np.where(mask)
    return [int(xx.min()),int(yy.min()),int(xx.max()+1),int(yy.max()+1)] if len(xx) else None

def warp(rgb,mask,A,size):
    # Premultiplied alpha avoids leaking black/old background at interpolated edges.
    f=mask.astype(np.float32)
    col=rgb.astype(np.float32)*f[:,:,None]
    alpha=cv2.warpAffine(f,A,size,flags=cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
    colors=cv2.warpAffine(col,A,size,flags=cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
    return colors,np.clip(alpha,0,1)

def compose(target,colors,alpha):
    return np.clip(np.rint(colors+target.astype(np.float32)*(1-alpha[:,:,None])),0,255).astype(np.uint8)

def projected_points(pts,cam,w,h):
    q=camera_xyz(pts,cam); ok=np.isfinite(q).all(1)&(q[:,2]>1)
    q=q[ok]; p=uv(q,cam)
    ok=(p[:,0]>=0)&(p[:,0]<w-1)&(p[:,1]>=0)&(p[:,1]<h-1)
    return np.rint(p[ok]).astype(int),q[ok,2]

def image_path(ds,cam):
    p=Path(cam['path']);return p if p.is_absolute() else ds['_root']/p

def overlay(img, corners, bbox, pts, cam):
    a=Image.fromarray(img.copy());d=ImageDraw.Draw(a)
    for i,j in EDGES:d.line([tuple(corners[i]),tuple(corners[j])],fill=(255,145,55),width=2)
    d.rectangle([bbox[0],bbox[1],bbox[2]-1,bbox[3]-1],outline=(60,240,130),width=2)
    d.text((bbox[0],max(0,bbox[1]-13)),'car | synthetic | review',fill=(60,240,130),stroke_width=1,stroke_fill=(0,0,0))
    p,_=projected_points(pts,cam,*a.size)
    for x,y in p:d.ellipse((int(x)-2,int(y)-2,int(x)+2,int(y)+2),fill=(50,220,255))
    return a

def sheet(out,src,mask,original,after,ov):
    # A separate diagnostic sheet; clean RGB remains unannotated.
    rgba=np.dstack([src,mask.astype(np.uint8)*255]); bb=mask_box(mask)
    cut=Image.fromarray(rgba).crop(bb); cut.thumbnail((590,285))
    canv=Image.new('RGB',(1280,820),(19,26,34));d=ImageDraw.Draw(canv)
    d.text((20,12),'P2 | ONE-CAMERA COPY-PASTE | REVIEW ONLY | no training export',fill='white')
    panels=[('Source donor (exact mask)',cut),('Original target',Image.fromarray(original)),('RGB after insertion',Image.fromarray(after)),('QC: orange cuboid / green 2D box / cyan LiDAR points',ov)]
    for i,(name,im) in enumerate(panels):
        x=16+i%2*632;y=42+i//2*382;d.text((x,y),name,fill='white');im=im.copy();im.thumbnail((616,348))
        if im.mode=='RGBA':canv.paste(im,(x+(616-im.width)//2,y+22+(348-im.height)//2),im)
        else:canv.paste(im,(x+(616-im.width)//2,y+22+(348-im.height)//2))
    canv.save(out/'comparison.jpg',quality=94)

def load_donor(folder,ds,core,insert):
    r=json.loads((folder/'report.json').read_text(encoding='utf-8'))
    if not r.get('recommended_method'):raise ValueError('Donor has no recommended mask.')
    fid,idx=r['donor_id'].rsplit('#',1);fr=ds['frames'][fid];b=fr['boxes'][int(idx)];cam=fr['cams'][r['camera']]
    if b['label']!='car' or b!=r['source_box']:raise ValueError('Donor box changed or wrong class.')
    if any(not np.allclose(cam[k],r['camera_calibration'][k],atol=1e-8) for k in ('R','t','K')):raise ValueError('Calibration changed.')
    p=image_path(ds,cam)
    if sha(p)!=r['source_image_sha256']:raise ValueError('Source image hash mismatch.')
    rgb=np.array(Image.open(p).convert('RGB')); mask=np.array(Image.open(folder/'recommended'/'mask_full.png').convert('L'))>127
    if mask.shape!=rgb.shape[:2] or not mask.any():raise ValueError('Invalid mask dimensions or empty mask.')
    mb=mask_box(mask);rgba=np.array(Image.open(folder/'recommended'/'donor_rgba.png').convert('RGBA')); x1,y1,x2,y2=mb
    if rgba.shape[:2]!=(y2-y1,x2-x1) or not np.array_equal(rgba[:,:,3]>127,mask[y1:y2,x1:x2]):raise ValueError('RGBA and mask do not match.')
    if not np.array_equal(rgba[:,:,:3][rgba[:,:,3]>127],rgb[y1:y2,x1:x2][mask[y1:y2,x1:x2]]):raise ValueError('RGBA source pixels do not match.')
    pts=core.read_pts(ds,fr); obj=pts[core.in_box(pts,b)]
    stored=np.load(folder/'lidar_points.npy',allow_pickle=False)
    if not np.array_equal(obj,stored) or len(obj)<core.MIN_PTS:raise ValueError('Stored donor points do not match dataset.')
    g=core.ground(ds,fr,pts,fr['boxes'],use_map=False); gz=float(g.z(b['x'],b['y']))
    if not -.15<=b['z']-b['height']/2-gz<=.3:raise ValueError('Source no longer satisfies P1 ground rule.')
    pr=project(b,cam,rgb.shape[1],rgb.shape[0],True)
    if not pr:raise ValueError('Source cuboid not fully visible.')
    return r,{'id':r['donor_id'],'box':b,'pts':obj,'group':fr.get('group'),'gz':gz},cam,rgb,mask,pr

def search(ds,core,insert,validate,d,scam,spr,rgb,mask,args,why):
    # Round-robin across scenes; fixed seed and finite search budget.
    groups=defaultdict(list);rng=np.random.default_rng(args.seed)
    for fid,fr in ds['frames'].items():
        if fr.get('source','real')!='real' or fr.get('group')==d['group'] or not fr.get('cams'):continue
        desc=str(fr.get('desc','')).lower()
        if any(s in desc for s in ('night','rain','dark','fog')):continue
        groups[fr.get('group','')].append(fid)
    keys=sorted(groups);rng.shuffle(keys)
    for k in keys:rng.shuffle(groups[k])
    ids=[]
    for i in range(max(map(len,groups.values()),default=0)):
        ids.extend(groups[k][i] for k in keys if i<len(groups[k]))
    ids=ids[:args.max_frames]
    h0,w0=rgb.shape[:2]; source_view=view(d['box'],scam); mb=mask_box(mask)
    for n,fid in enumerate(ids,1):
        fr=ds['frames'][fid];scene=core.read_pts(ds,fr);boxes=fr['boxes'];g=core.ground(ds,fr,scene,boxes); obst=insert.obstacles(scene,g)
        print(f'Search {n}/{len(ids)} | {fr.get("group")} | {fid[:8]}',flush=True)
        # Actual P1 geometry; sample angles deterministically, same horizontal range.
        angles=np.arange(0,360,args.angle_step,dtype=float);rng.shuffle(angles)
        cameras={}
        for name,cam in fr['cams'].items():
            p=image_path(ds,cam)
            if not p.is_file():continue
            with Image.open(p) as im:w,h=im.size
            real=[q['roi'] for b in boxes if (q:=project(b,cam,w,h)) is not None]
            cameras[name]=(cam,w,h,real,p)
        for deg in angles:
            rad=math.radians(float(deg));p,b=insert.rotate(d['pts'],d['box'],rad)
            # cheap P1 pre-checks before expensive LiDAR z-buffer
            dz=float(g.z(b['x'],b['y'])-d['gz'])
            if not math.isfinite(dz) or abs(dz)>insert.MAX_DZ:why['p1_dz']+=1;continue
            preview=dict(b,z=b['z']+dz)
            if not g.on_road(preview):why['p1_off_road']+=1;continue
            if any(core.bev_overlap(preview,o,insert.GAP) for o in boxes+[core.EGO]):why['p1_overlap']+=1;continue
            if core.wrong_way(g,preview) or core.in_box(obst,preview,.2).sum()>insert.FREE_K:why['p1_obstacle_or_lane']+=1;continue
            for name,(cam,w,h,real,path) in cameras.items():
                q=project(preview,cam,w,h,True)
                if not q:continue
                delta=angdiff(source_view,view(preview,cam))
                if delta>10:why['view_angle']+=1;continue
                A,err,sv=affine(spr['corners'],q['corners'])
                if np.linalg.det(A[:,:2])<=0 or sv.min()<.65 or sv.max()>1.25 or sv.max()/sv.min()>1.25 or err>5:why['warp_geometry']+=1;continue
                roi=q['roi']
                if any(intersect(roi,r)>0.02*area(roi) for r in real):why['camera_box_overlap']+=1;continue
                # Actual P1 fit, including LiDAR occlusion and ground checks.
                reject=Counter();hit=insert.fit(d,p.copy(),dict(b),scene,boxes,g,obst,reject,{'dth':float(rad)})
                if not hit:why.update({'fit_'+k:v for k,v in reject.items()});continue
                rest,obj,new,info=hit
                if len(obj)<max(core.MIN_PTS,.70*len(d['pts'])):why['lidar_visibility']+=1;continue
                syn=dict(new,synthetic=True,donor=d['id'],**info)
                # Do not reuse source instance/annotation identities for a new object.
                syn.pop('ann',None);syn.pop('inst',None)
                allpts=np.vstack([rest,obj]);recounted,dropped=core.recount(allpts,boxes+[syn]);syn=next((x for x in recounted if x.get('synthetic') and x.get('donor')==d['id']),None)
                if not syn:why['empty_after_recount']+=1;continue
                codes,metrics=validate.check_box(syn,boxes,g,obst,allpts,{})
                if any(c.startswith('E') for c in codes):why['p1_qc_error']+=1;continue
                # Verify warp remains within projected target silhouette envelope.
                colors,alpha=warp(rgb,mask,A,(w,h));binary=alpha>=.5; bb=mask_box(binary)
                if not bb:why['empty_warp']+=1;continue
                x1,y1,x2,y2=roi;outside=binary.copy();outside[y1:y2,x1:x2]=False
                if outside.sum()>.02*binary.sum():why['mask_outside_roi']+=1;continue
                # Conservative sparse check against original scene's elevated foreground.
                xy,z=projected_points(obst,cam,w,h)
                nearer=(z<q['zmin']-.5)
                # Reject if any substantially nearer original elevated point lands on the pasted silhouette.
                if np.any(binary[xy[nearer,1],xy[nearer,0]]):why['foreground_depth']+=1;continue
                objxy,_=projected_points(obj,cam,w,h)
                # Approximate alignment, not a verified camera visibility mask.
                coverage=float(binary[objxy[:,1],objxy[:,0]].mean()) if len(objxy) else 0.
                if coverage<.65:why['inserted_point_mask_support']+=1;continue
                target=np.array(Image.open(path).convert('RGB'))
                # Avoid night-like target images, but no photometric correction yet.
                if np.median(target)<45:why['dark_target']+=1;continue
                after=compose(target,colors,alpha)
                other=[k for k,(cc,ww,hh,_,_) in cameras.items() if k!=name and project(syn,cc,ww,hh) is not None]
                return dict(fid=fid,fr=fr,name=name,cam=cam,path=path,target=target,after=after,binary=binary,alpha=alpha,bb=bb,roi=roi,corners=q['corners'],A=A,err=err,scales=sv,angle=delta,pts0=scene,pts=allpts,obj=obj,syn=syn,boxes=recounted,dropped=dropped,codes=codes,metrics=metrics,coverage=coverage,other=other,searched=n)
        why['frames_without_match']+=1
    return None

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--project',type=Path,required=True);ap.add_argument('--donor-dir',type=Path,required=True);ap.add_argument('--seed',type=int,default=42);ap.add_argument('--max-frames',type=int,default=60);ap.add_argument('--angle-step',type=int,default=10)
    args=ap.parse_args();project=args.project.resolve();folder=args.donor_dir.resolve()
    if not 1<=args.max_frames<=404 or not 2<=args.angle_step<=30:ap.error('max-frames 1..404; angle-step 2..30')
    sys.path.insert(0,str(project));import core,insert,validate
    cv2.setNumThreads(4);ds=core.load_ds(project/'data'/'nusc.json')
    r,d,scam,rgb,mask,spr=load_donor(folder,ds,core,insert)
    print(f'Verified donor {d["id"]} | {len(d["pts"])} points | {r["camera"]} | review only',flush=True)
    out=project/'outputs'/'camera_composite_step5'/datetime.now().strftime('%Y%m%d_%H%M%S_%f');out.mkdir(parents=True)
    why=Counter();start=time.perf_counter();hit=search(ds,core,insert,validate,d,scam,spr,rgb,mask,args,why)
    report={'stage':'P2_SINGLE_CAMERA_COMPOSITE_MVP','training_ready':False,'fusion_ready':False,'donor_id':d['id'],'source_camera':r['camera'],'source_image_sha256':r['source_image_sha256'],'source_mask_sha256':sha(folder/'recommended'/'mask_full.png'),'source_qc':r['qc_status'],'seed':args.seed,'max_frames':args.max_frames,'angle_step_deg':args.angle_step,'rejections':dict(why),'elapsed_seconds':round(time.perf_counter()-start,3),'limitations':['Single camera only; no complete multi-camera fusion export.','2D affine warp from cuboid corners is an approximation, not a textured 3D reconstruction.','Sparse foreground test and geometric ground estimate do not prove camera occlusion or road semantics.','No lighting, shadow, dense depth, or weather correction.','Only the inserted 2D annotation is exported for review, not all real-object labels.','Donor and placement require independent human QC.']}
    if hit is None:
        report['status']='NO_SAFE_CANDIDATE';dump(out/'report.json',report);print(f'NO_SAFE_CANDIDATE | {dict(why)}\nOutput: {out}');return 2
    t=hit; Image.fromarray(t['target']).save(out/'original.png');Image.fromarray(t['after']).save(out/'augmented.png');Image.fromarray(t['binary'].astype(np.uint8)*255).save(out/'inserted_mask.png')
    ov=overlay(t['after'],t['corners'],t['bb'],t['obj'],t['cam']);ov.save(out/'alignment_preview.png');sheet(out,rgb,mask,t['target'],t['after'],ov)
    np.save(out/'points_original.npy',t['pts0'],allow_pickle=False);np.save(out/'points_augmented.npy',t['pts'],allow_pickle=False);np.save(out/'inserted_points.npy',t['obj'],allow_pickle=False)
    dump(out/'boxes_3d.json',{'boxes':t['boxes'],'dropped':t['dropped']});dump(out/'inserted_annotation_2d.json',{'class':'car','bbox_xyxy':t['bb'],'mask':'inserted_mask.png','camera':t['name'],'donor_id':d['id'],'synthetic':True,'qc_status':'REVIEW_REQUIRED','training_ready':False})
    report.update(status='RGB_INSERTED_REVIEW_REQUIRED',target_frame_id=t['fid'],target_scene=t['fr'].get('group'),target_camera=t['name'],target_image=str(t['path']),target_image_sha256=sha(t['path']),target_calibration={k:t['cam'][k] for k in ('K','R','t')},inserted_box=t['syn'],bbox_2d_xyxy=t['bb'],projected_roi_xyxy=t['roi'],affine=t['A'].tolist(),corner_rmse_px=t['err'],warp_scales=t['scales'].tolist(),view_delta_deg=t['angle'],points_before=len(t['pts0']),points_after=len(t['pts']),inserted_points=len(t['obj']),inserted_point_mask_coverage=t['coverage'],p1_qc_codes=t['codes'],p1_qc_metrics=t['metrics'],other_cameras_with_projected_roi=t['other'],searched_frames=t['searched'])
    dump(out/'report.json',report)
    print(f'RGB_INSERTED_REVIEW_REQUIRED | {report["target_scene"]} | {t["name"]} | {len(t["obj"])} LiDAR points | mask coverage {t["coverage"]:.1%} | corner RMSE {t["err"]:.2f}px\nOutput: {out}\nReview only. No P1 or original dataset files changed.')
    return 0

if __name__=='__main__':raise SystemExit(main())
