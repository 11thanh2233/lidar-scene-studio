"""Offline feasibility probe. Render only triangles supported by observed returns."""
import argparse
from pathlib import Path
import sys

import cv2
import numpy as np
from PIL import Image
from scipy.spatial import Delaunay

from multiview_assets import AssetCatalog, center, yaw_rotation
import p2_render as r


def observed_triangles(entry, catalog):
    with np.load(catalog.root/catalog.anchors[entry['donor_id']]['geometry'],allow_pickle=False) as saved:
        local=saved['local_points']
        points=saved['sensor_points']
    camera=r.m.camera_xyz(points,entry['calibration'])
    near=np.flatnonzero(camera[:,2]>1)
    uv=r.m.uv(camera[near],entry['calibration'])
    x,y,x2,y2=entry['crop_xyxy']
    rounded=np.rint(uv).astype(int)
    good=((rounded>=[x,y])&(rounded<[x2,y2])).all(axis=1)
    near=near[good]; uv=uv[good]; rounded=rounded[good]
    with Image.open(catalog.root/entry['mask_crop']) as mask:
        supported=np.asarray(mask.convert('L'))>0
    good=supported[rounded[:,1]-y,rounded[:,0]-x]
    near=near[good];uv=uv[good];rounded=rounded[good]
    order=np.argsort(camera[near,2]); _,unique=np.unique(rounded[order],axis=0,return_index=True)
    chosen=near[order[unique]];uv=uv[order[unique]]
    r.require(len(chosen)>=4,'TOO_FEW_OBSERVED_SURFACE_RETURNS')
    faces=Delaunay(uv).simplices
    xyz=local[chosen]
    p=uv[faces]; q=xyz[faces]; z=camera[chosen,2][faces]
    spatial=np.linalg.norm(q-np.roll(q,1,axis=1),axis=2).max(axis=1)
    projected=np.linalg.norm(p-np.roll(p,1,axis=1),axis=2).max(axis=1)
    edges=(p+np.roll(p,1,axis=1))/2
    probes=np.rint(np.concatenate((edges,p.mean(axis=1,keepdims=True)),axis=1)).astype(int)
    inside=supported[probes[:,:,1]-y,probes[:,:,0]-x].all(axis=1)
    keep=(spatial<=.9)&(projected<=40)&(np.ptp(z,axis=1)<=.55)&inside
    return xyz,faces[keep]


def raster_depth(points, faces, camera, image_shape):
    h,w=image_shape
    view=r.m.camera_xyz(points,camera)
    zbuf=np.full((h,w),np.inf,np.float32)
    for face in faces:
        v=view[face]
        if np.min(v[:,2])<=1:continue
        xy=r.m.uv(v,camera)
        lo=np.maximum(np.floor(xy.min(axis=0)).astype(int),[0,0])
        hi=np.minimum(np.ceil(xy.max(axis=0)).astype(int)+1,[w,h])
        if np.any(lo>=hi):continue
        basis=np.column_stack((xy[1]-xy[0],xy[2]-xy[0]))
        if abs(np.linalg.det(basis))<1e-6:continue
        yy,xx=np.mgrid[lo[1]:hi[1],lo[0]:hi[0]]
        uv=(np.stack((xx,yy),axis=-1)-xy[0])@np.linalg.inv(basis).T
        inside=(uv>=0).all(axis=-1)&(uv.sum(axis=-1)<=1)
        a,b=uv[inside].T
        z=1/((1-a-b)/v[0,2]+a/v[1,2]+b/v[2,2])
        rr,cc=yy[inside],xx[inside]
        zbuf[rr,cc]=np.minimum(zbuf[rr,cc],z)
    return zbuf


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--project',type=Path,required=True)
    ap.add_argument('--baseline',type=Path,required=True)
    args=ap.parse_args()
    sys.path.insert(0,str(args.project))
    import app
    catalog=AssetCatalog()
    exact=r.read(args.baseline)[0]
    ds=app.get_ds('nusc.json');frame=ds['frames'][exact['frame_id']]
    cloud=app.core.read_pts(ds,frame)
    g=app.core.ground(ds,frame,cloud,frame['boxes'])
    obstacles=cloud[np.asarray(g.h)>app.OBST_H[0]]
    out=args.baseline.parent/'mesh_probe';out.mkdir(exist_ok=True)
    results=[]
    # Probe one known source asset with an affine failure. Never extrapolate
    # triangles to an unobserved surface or change the production renderer.
    box=next(b for b in exact['boxes'] if b['donor'].startswith('5b7cb170'))
    anchor=catalog.anchors[box['donor']]
    entry=next(q for q in catalog.matches(anchor['scene'],anchor['box'])
               if q['donor_id']==box['donor'] and q['camera']=='CAM_BACK')
    vertices,faces=observed_triangles(entry,catalog)
    points=vertices@yaw_rotation(box).T+center(box)
    for name in ('CAM_BACK','CAM_BACK_RIGHT'):
        cam=frame['cams'][name]
        image=r.rgb(app.core._abs(ds,cam['path']));h,w=image.shape[:2]
        pr=r.projection(box,cam,w,h)
        depth=raster_depth(points,faces,cam,(h,w))
        supported=np.isfinite(depth); visible=None; rejection=None
        if pr is not None and supported.any():
            try:
                visible,_=r.clip_foreground(image,cam,box,pr,frame['boxes'],obstacles,supported,depth)
            except ValueError as exc:
                rejection=str(exc)
        overlay=image.copy()
        overlay[supported]=np.rint(.45*image[supported]+.55*np.array([50,175,255])).astype(np.uint8)
        Image.fromarray(overlay).save(out/f'{name}_observed_coverage.jpg',quality=90)
        results.append(dict(donor_id=box['donor'],source_camera=entry['camera'],target_camera=name,
                    observed_vertices=len(vertices),supported_triangles=len(faces),
                    projected_pixels=int(supported.sum()),target_roi_pixels=r.m.area(pr['roi']) if pr else 0,
                    visible_pixels=int(visible.sum()) if visible is not None else None,
                    rejection=rejection,annotation='GEOMETRY_ONLY_NOT_RGB_REVIEW'))
    r.write(out/'summary.json',results)
    print(results,flush=True)


if __name__=='__main__':
    main()
