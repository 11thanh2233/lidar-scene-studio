"""Geometry-only occlusion tests with a calibrated synthetic camera.
No claims about real silhouettes, depth or nuScenes accuracy.
"""
import numpy as np
import cv2
import p2_render as r

w,h=320,200
cam={'K':[[220,0,160],[0,220,100],[0,0,1]],'R':[[0,-1,0],[0,0,-1],[1,0,0]],'t':[0,0,0]}
background=np.full((h,w,3),110,np.uint8)
I=np.array([[1.,0.,0.],[0.,1.,0.]])
empty=np.empty((0,3))

def box(x,y=0,z=0,length=4,width=2,height=1.5,synthetic=True):
    return dict(x=x,y=y,z=z,length=length,width=width,height=height,yaw=0.,label='car',synthetic=synthetic)

def fixture(b,color):
    p=r.projection(b,cam,w,h);assert p is not None and p['corners'] is not None
    # Fill a stylized silhouette inside the actual cuboid projection.
    mask=np.zeros((h,w),np.uint8)
    hull=cv2.convexHull(np.rint(p['corners']).astype(np.int32))
    cv2.fillConvexPoly(mask,hull,1)
    mask=cv2.erode(mask,np.ones((3,3),np.uint8)).astype(bool)
    # Sample real 3D rays through an interior part of the box to build
    # consistent projected LiDAR checks rather than using arbitrary points.
    rng=np.random.default_rng(4);pts=np.array([b['x'],b['y'],b['z']])+rng.uniform(-.24,.24,(40,3))*[b['length'],b['width'],b['height']]
    im=background.copy();im[mask]=color
    return p,mask,im,pts

def layer(b,color,others=(),obstacles=empty,index=0):
    p,mask,im,pts=fixture(b,color)
    out,visible,q=r.composite(background,cam,b,p,list(others),obstacles,pts,im,mask,I)
    return ({'box':b,'index':index,'class':'car','roi_xyxy':p['roi'],**q},out,visible)

far=box(18)
near=box(11,0.7,synthetic=False)
base=layer(far,(200,70,30));behind=layer(far,(200,70,30),[box(25,synthetic=False)])
assert base[0]['real_occluded_pixels']==behind[0]['real_occluded_pixels']==0
assert np.array_equal(base[1],behind[1])
print('PASS: overlapping projection of a real box BEHIND target does not block it')
partial=layer(far,(200,70,30),[near])
out,rs=r.resolve_camera_layers(background,cam,[partial]);rec,mask=rs[0]
assert rec['occluded'] and 0<rec['occlusion_fraction']<1,rec
assert np.array_equal(out[~mask],background[~mask])
assert rec['real_occluded_pixels']>0 and rec['synthetic_occluded_pixels']==0
assert rec['visibility_status']=='PARTIALLY_OCCLUDED_ESTIMATED'
print('PASS: nearer real cuboid proxy clips only occluded pixels; partial occlusion recorded')
full=layer(far,(200,70,30),[box(10,width=4,height=3,synthetic=False)])
out,rs=r.resolve_camera_layers(background,cam,[full]);rec,mask=rs[0]
assert rec['status']=='FULLY_OCCLUDED_ESTIMATED' and not mask.any() and rec['occlusion_fraction']==1
assert np.array_equal(out,background)
assert not np.array_equal(r.cuboid_overlay(out,[rec],cam),out)
print('PASS: fully occluded target remains labeled, no RGB ghost, overlay separate')

# At z=1 m a partly visible box needs clipped edges on the LiDAR-only layer.
# Its eight matching target corners are still unavailable to the RGB warp.
crossing=box(2.,length=3.,width=.8,height=.6)
pr=r.projection(crossing,cam,w,h)
assert pr and pr['corners'] is None
failed=dict(status='NOT_RENDERED',box=crossing,index=5,roi_xyxy=pr['roi'],**{'class':'car'})
display=r.cuboid_overlay(background,[failed],cam,include_failed=True)
assert np.array_equal(background,r.cuboid_overlay(background,[failed],cam))
assert np.any(np.all(display[150:168,42:75]==[105,186,255],axis=2)), 'clipped edge pixels missing'
assert np.array_equal(background,r.cuboid_overlay(background,[dict(failed,box=box(-3.))],cam,include_failed=True))
try:r.geometry(crossing,cam,pr,crossing,cam,pr);raise AssertionError('affine accepted missing corners')
except ValueError as exc:assert str(exc)=='TARGET_CROSSES_NEAR_PLANE'
print('PASS: clipped near-plane cuboid is visible on the LiDAR-only layer; RGB status remains unresolved')

# Two synthetic cars, far layer and nearer layer with partially overlapping masks.
front=box(11,1.0);back=box(18)
def pair(reverse=False):
    layers=[layer(front,(20,200,70),index=1),layer(back,(200,70,30),index=2)]
    if reverse:layers.reverse()
    out,rs=r.resolve_camera_layers(background,cam,layers);return out,{q['index']:(q,mask) for q,mask in rs}
a,m1=pair();b,m2=pair(True)
assert np.array_equal(a,b)
assert m1[2][0]['synthetic_occluded_pixels']>0 and m1[2][0]['occluded']
assert m1[1][0]['synthetic_occluded_pixels']==0
assert not (m1[1][1]&m1[2][1]).any()
assert np.array_equal(m1[2][1],m2[2][1])
print('PASS: synthetic mask z-buffer keeps nearer car, no duplicate visible pixels, independent of insertion order')
p,mask,im,pts=fixture(far,(200,70,30))
frag=mask.copy();x1,y1,x2,y2=p['roi'];frag[:,x1+(x2-x1)//4:]=False
try:r.source_shape_qc(frag,p['roi']);raise AssertionError('fragment accepted')
except ValueError as e:assert 'SOURCE_MASK_INCOMPLETE_SILHOUETTE' in str(e)
print('PASS: reject grossly incomplete source mask, not mislabeled as target occlusion')
# Unannotated close obstacle stays unresolved, rather than painting a vehicle over it.
try:layer(far,(200,70,30),obstacles=np.array([[8.,0.,0.]]));raise AssertionError('foreground overwritten')
except ValueError as e:assert 'UNRESOLVED_NEARER_LIDAR_FOREGROUND' in str(e)
print('PASS: unexplained nearer LiDAR foreground blocks render')
print('ALL OCCLUSION TESTS PASSED (calibrated synthetic geometry only)')

# End-to-end renderer/bridge accounting of a fully hidden car and a visible
# car in the same scene, without running neural models or the P1 search.
if __name__=='__main__':
    import argparse,sys,tempfile
    from pathlib import Path
    from PIL import Image
    from p1p2 import Bridge
    p=argparse.ArgumentParser();p.add_argument('--project',type=Path,required=True);args=p.parse_args()
    sys.path.insert(0,str(args.project));import core
    with tempfile.TemporaryDirectory() as t:
        job=Path(t);token='a'*32
        targets=[box(18),box(18,6)];prepared={};sources={};cloud=[]
        for i,b in enumerate(targets):
            p0,sm,im,pts=fixture(b,(200,70,30) if i==0 else (20,200,70))
            b['donor']=f'source{i}#0';b['n_pts']=len(pts)
            src={k:v for k,v in b.items() if k not in ('donor','synthetic')}
            sources[f'source{i}']={'source':'real','boxes':[src]}
            prepared[b['donor']]=[('CAM_FRONT',cam,im,p0,sm,{'method':'TEST_FIXTURE','source_image_sha256':'fixture','mask_sha256':r.array_hash(sm)})]
            cloud.append(np.c_[pts,np.ones(len(pts))])
        cloud=np.vstack(cloud).astype(np.float32)
        real=box(10,width=4,height=3,synthetic=False)
        cameras={}
        for n in r.CAMERAS:
            path=job/(n+'_original.png');Image.fromarray(background).save(path)
            c=cam if n=='CAM_FRONT' else {**cam,'R':[[0,1,0],[0,0,-1],[-1,0,0]]}
            cameras[n]={'original':path.name,'sha256':r.sha(path),'meta':c}
        boxes=[real]+targets
        req={'token':token,'dataset':'fixture','frame_id':'target','dataset_root':str(job),'frame':{'boxes':[real]},'sources':sources,'boxes':boxes,'weather':'none','cameras':cameras,'points_sha256':r.array_hash(cloud),'requested_objects':2,'p2_preflight':{}}
        r.write(job/'input.json',req);np.save(job/'cloud.npy',cloud);np.save(job/'obstacles.npy',empty)
        result=r.render(args.project,job,2,job,prepared_views=prepared)
        assert result['status']=='RGB_REVIEW_READY',result['errors']
        assert result['visible_object_camera_pairs']==2 and result['rendered_object_camera_pairs']==1 and result['resolved_object_camera_pairs']==2 and result['fully_occluded_object_camera_pairs']==1
        assert result['inserted_annotations_2d'][0]['occluded'] is True and result['inserted_annotations_2d'][0]['bbox_xyxy'] is None
        bridge=Bridge.__new__(Bridge);bridge.verify_report({'job':job,'token':token,'points':cloud,'boxes':boxes},result)
        assert result['boxes']==boxes and not result['training_ready']
        print('PASS: renderer + bridge verify fully hidden car and visible car; per-camera occlusion annotation, exact 3D geometry and clean RGB')
