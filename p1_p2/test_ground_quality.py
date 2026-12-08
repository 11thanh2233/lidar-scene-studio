"""Focused regression tests; all geometry is constructed, not nuScenes."""
import sys, argparse
from pathlib import Path
from collections import Counter
import numpy as np
import cv2
import p2_render as r
from p2_ground import GroundContact

p=argparse.ArgumentParser();p.add_argument('--project',type=Path,required=True);args=p.parse_args()
sys.path.insert(0,str(args.project));import core,insert

# A broad but extremely thin fragment used to pass the extent-only check.
roi=[0,0,100,60];good=np.zeros((60,100),bool);good[8:54,8:92]=True
assert r.source_shape_qc(good,roi)['source_mask_roi_fill']>.30
bad=np.zeros((60,100),np.uint8);cv2.line(bad,(2,58),(97,2),1,13)
try:r.source_shape_qc(bad.astype(bool),roi);raise AssertionError('fragment accepted')
except ValueError as e:assert 'INCOMPLETE_SILHOUETTE' in str(e)
print('PASS: full synthetic body accepted; diagonal fragment with broad extents rejected')
provider=r.Masks(Path('.'),None,2)
try:provider.get(None,None,None,None,'c567f9b8e9f34817acdc9c49d791c557#27','CAM_BACK',None,None,None,None);raise AssertionError('known failed donor accepted')
except ValueError as e:assert 'QUARANTINED' in str(e)
print('PASS: user-confirmed incomplete donor excluded before model inference')
# Source occlusion is evaluated before copying an incomplete source view.
cam={'K':[[220,0,160],[0,220,100],[0,0,1]],'R':[[0,-1,0],[0,0,-1],[1,0,0]],'t':[0,0,0]}
box=dict(x=18.,y=0.,z=0.,length=4.,width=2.,height=1.5,yaw=0.,label='car')
pr=r.projection(box,cam,320,200)
assert r.source_occlusion_qc(box,cam,pr['roi'],[box,dict(box,x=25.)],320,200)['source_occlusion_proxy_fraction']==0
try:r.source_occlusion_qc(box,cam,pr['roi'],[box,dict(box,x=10.,width=4.,height=3.)],320,200);raise AssertionError('source blocked by nearer box accepted')
except ValueError as e:assert 'SOURCE_OCCLUDED' in str(e)
print('PASS: source view blocked by nearer annotated box rejected; farther box not rejected')
# Flat road with explicit ground support and a donor with 25 cm bottom gap.
x,y=np.meshgrid(np.arange(-30.,31.,.4),np.arange(-30.,31.,.4));xyz=np.c_[x.ravel(),y.ravel(),np.full(x.size,-1.8),np.ones(x.size)].astype('float32')
fr={'boxes':[]};ds={};g=core.Ground(xyz,[]);g.road[:]=True;g.obst[:]=False
b=dict(x=15.,y=0.,z=-.75,length=4.,width=2.,height=1.6,yaw=0.,label='car')
rng=np.random.default_rng(7);pts=np.c_[rng.uniform(13.3,16.7,400),rng.uniform(-.8,.8,400),rng.uniform(-1.4,-.15,400),np.ones(400)].astype('float32')
d={'box':b,'pts':pts,'gz':-1.8,'id':'fixture#0'}
contact=GroundContact(core,ds,fr,xyz,g);adj,q=contact.plan(b,d,.5)
assert abs(q['original_max_gap_m']-.25)<1e-5 and abs(q['max_gap_m']-.02)<1e-5 and abs(q['dz_correction_m']+.23)<1e-5,q
b0=dict(b);p0=pts.copy();res=insert.fit(adj,p0,b0,xyz,[],g,insert.obstacles(xyz,g),Counter(),{'p2_ground':q})
assert res is not None
rest,obj,final,info=res
assert abs(final['z']-(b['z']-.23))<1e-5 and np.allclose(p0[:,2],pts[:,2]-.23,atol=1e-5) and info['p2_ground']==q
assert core.in_box(obj,final).all()
print('PASS: ground correction 25 cm -> 2 cm estimated cuboid gap; actual original P1 fit shifts points and cuboid together')
# Remove all nearby supporting returns, retain interpolated P1 grid. Reject.
keep=np.hypot(xyz[:,0]-15,xyz[:,1])>7
class GridSubset:
    h=g.h[keep]
    def z(self,*a):return g.z(*a)
try:GroundContact(core,ds,fr,xyz[keep],GridSubset()).plan(b,d,.5);raise AssertionError('unsupported ground accepted')
except ValueError as e:assert 'GROUND_TOO_FEW_ROAD_RETURNS' in str(e)
print('PASS: unsupported footprint rejected rather than using invented height')
# Road rising 6% along +x: tilt the cuboid onto the plane (nose up) instead of rejecting it.
import math
slope=xyz.copy();slope[:,2]+=.06*(slope[:,0]-15.);gs=core.Ground(slope,[]);gs.road[:]=True;gs.obst[:]=False
adj,q=GroundContact(core,ds,fr,slope,gs).plan(b,d,.5)
assert abs(q['tilt'][0]+math.atan(.06))<2e-3 and abs(q['tilt'][1])<2e-3 and abs(q['max_gap_m']-.02)<2e-3,q
p1,b1=pts.copy(),dict(b);insert.incline(p1,b1,*q['tilt'])
res=insert.fit(adj,p1,b1,slope,[],gs,insert.obstacles(slope,gs),Counter(),{'p2_ground':q})
assert res is not None and core.in_box(res[1],res[2]).all() and res[2]['pitch']<0
print('PASS: 6%% grade -> cuboid and donor points tilted together (pitch %.2f deg), still inside the box'%math.degrees(res[2]['pitch']))
# Donor photographed on a 4% grade (its wheels are not level in the box): tilt only by the 2% difference.
wheels=[dict(xy_local_m=[sx*1.3,sy*.8],z_relative_to_box_m=-.8+.04*sx*1.3) for sx in (-1,1) for sy in (-1,1)]
adj,q=GroundContact(core,ds,fr,slope,gs).plan(b,d,.5,wheels)
assert abs(q['tilt'][0]+math.atan(.06)-math.atan(.04))<3e-3 and abs(q['tilt'][1])<3e-3,q
print('PASS: donor on 4%% grade, target 6%% -> wheels on road with pitch %.2f deg'%math.degrees(q['tilt'][0]))
steep=xyz.copy();steep[:,2]+=.15*(steep[:,0]-15.);gt=core.Ground(steep,[]);gt.road[:]=True;gt.obst[:]=False
try:GroundContact(core,ds,fr,steep,gt).plan(b,d,.5);raise AssertionError('15% grade accepted')
except ValueError as e:assert 'GROUND_' in str(e),e
print('PASS: 15% grade still rejected')
print('ALL GROUND AND MASK QUALITY REGRESSIONS PASSED (constructed fixtures)')


# A side-on commercial camera view exposes both axle positions.
side_car = dict(x=16.,y=0.,z=-.3,length=4.,width=2.,height=1.4,yaw=np.pi/2,
                p2_ground={'plane_relative_center':[0.,0.,-1.]})
points = np.array([[15.2,-1.2,-1.],[15.2,1.2,-1.]])
pixels = r.m.uv(r.m.camera_xyz(points,cam),cam)
contacts = [{'pixel':pix,'xy_local_m':[axle,.8],'z_relative_to_box_m':-.7}
            for pix,axle in zip(pixels,[-1.2,1.2])]
identity = np.array([[1.,0.,0.],[0.,1.,0.]])
assert r.validate_wheel_contacts(side_car,cam,identity,contacts,(320,200))['axles_in_frame']==2
try:
    r.validate_wheel_contacts(side_car,cam,identity,contacts[:1],(320,200))
    raise AssertionError('Side-on vehicle passed with only one measured axle')
except ValueError as exc:
    assert str(exc)=='TARGET_WHEEL_CONTACT_NEEDS_BOTH_AXLES'
print('PASS: side-on car needs evidence at both axles')

from p2_ground import LaneHeadings, sample_centerline
arc = dict(start_pose=[0.,0.,0.],shape='LSL',radius=10.,segment_length=[5*np.pi,0.,0.])
samples = sample_centerline([arc])
assert np.allclose(samples[-1],[10.,10.,np.pi/2])
assert abs(LaneHeadings.difference(np.deg2rad(235.55),np.deg2rad(86.65))) > LaneHeadings.MAX_DEVIATION
print('PASS: curved lane tangent follows the map and the reported yaw is rejected')
