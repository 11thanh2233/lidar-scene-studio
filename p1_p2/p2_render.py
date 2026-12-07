"""Render exact P1 placements, never call P1 search/fit or alter its outputs.
Conservative single-view copy-paste per visible camera. Human-review only.
"""
from __future__ import annotations
import argparse, hashlib, json, math, os, sys, traceback
from pathlib import Path
# Local nuScenes semantic-prior images have up to 1.2 Gpixels. The map
# reader checks the native PNG header and decodes at one-quarter resolution.
os.environ.setdefault('OPENCV_IO_MAX_IMAGE_PIXELS', '1250000000')
import cv2
import numpy as np
from PIL import Image
import camera_composite_step5_v2 as m
import camera_ai_step3 as ai
from p2_classes import PHOTO_CLASSES, TWO_AXLES_EXPECTED, WHEELED
from multiview_assets import AssetCatalog, camera_in_anchor, track_key

CAMERAS=('CAM_FRONT_LEFT','CAM_FRONT','CAM_FRONT_RIGHT','CAM_BACK_LEFT','CAM_BACK','CAM_BACK_RIGHT')
GEOM=('x','y','z','yaw','length','width','height')
# Manually reviewed bad source: P1 #70 in the user's CAM_BACK screenshot.
# Quarantine is non-destructive and applies to all its camera views.
QUARANTINED_DONORS={'c567f9b8e9f34817acdc9c49d791c557#27'}

def require(ok,msg):
    if not ok: raise ValueError(msg)
def read(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def write(p,doc):Path(p).write_text(json.dumps(doc,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def array_hash(a):return hashlib.sha256(np.ascontiguousarray(a).tobytes()).hexdigest()
def rgb(p):
    with Image.open(p) as im:return np.array(im.convert('RGB'))
def daylight(fr):return not any(x in str(fr.get('desc','')).lower() for x in ('night','rain','dark','fog','dusk'))

def nighttime(frame):
    return any(word in str(frame.get("desc", "")).lower() for word in ("night", "dark", "dusk"))


def mesh_lighting_supported(frame):
    return daylight(frame) or nighttime(frame)


def projection(box,cam,w,h):
    # Use clipping for visibility detection. Warp requires all corners in front;
    # may be partially outside image, never extrapolate source silhouette.
    p=m.project(box,cam,w,h,False)
    if p is None:return None
    q=m.camera_xyz(m.xyz(box),cam)
    if np.min(q[:,2])>m.NEAR_PLANE_M:p['corners']=m.uv(q,cam)
    return p

def geometry(srcbox,scam,spr,box,cam,tpr,contacts=None):
    require(tpr['corners'] is not None,'TARGET_CROSSES_NEAR_PLANE')
    angle=m.angdiff(m.view(srcbox,scam),m.view(box,cam))
    require(angle<=10,'VIEW_ANGLE_OVER_10_DEG')
    source, target = spr['corners'], tpr['corners']

    def quality(matrix):
        sv = np.linalg.svd(matrix[:,:2],compute_uv=False)
        residual = np.c_[source,np.ones(len(source))] @ matrix.T - target
        rmse = float(np.sqrt(np.mean(np.square(residual).sum(axis=1))))
        ok = (np.isfinite(matrix).all() and np.linalg.det(matrix[:,:2]) > 0
              and sv.min() >= .65 and sv.max() <= 1.25 and sv.max()/sv.min() <= 1.25 and rmse <= 5.)
        return ok,rmse,sv

    A,_,_ = m.affine(source,target)
    anchored = False
    if contacts:
        local = np.array([row['xy_local_m'] for row in contacts])
        xyz = transform_wheel_contacts(box,local,contacts)
        camera_points = m.camera_xyz(xyz,cam)
        if np.all(camera_points[:,2] > 1.):
            source_pixels = np.asarray([row['pixel'] for row in contacts])
            target_pixels = m.uv(camera_points,cam)
            # The correspondences are rigidly transformed 3D tire positions.
            # Keep the original view, corner and scale limits on the fit.
            fixed = np.c_[source,np.ones(len(source))]
            anchors = np.c_[source_pixels,np.ones(len(source_pixels))]
            w = math.sqrt(2.)
            fit = np.linalg.lstsq(np.vstack([fixed,w*anchors]),
                                  np.vstack([target,w*target_pixels]),rcond=None)[0].T
            before = np.linalg.norm(anchors@A.T-target_pixels,axis=1).max()
            after = np.linalg.norm(anchors@fit.T-target_pixels,axis=1).max()
            if quality(fit)[0] and (not quality(A)[0] or before > 2.5 and after < before):
                A = fit
                anchored = True

    ok,err,sv = quality(A)
    require(ok,'AFFINE_GEOMETRY_FAILED')
    return A,{'view_delta_deg':float(angle),'corner_rmse_px':err,'affine_singular_values':sv.tolist(),
              'wheel_anchored_projection':anchored}


class Masks:
    def __init__(self, project, bank, threads, include_offline=False):
        from strict_masks import allowed_bank, approved, offline_bank
        self.project = project
        self.threads = threads
        self.memo = {}
        self.prepared = {}
        self.approved_keys = approved()
        self.reviewed = allowed_bank(project, bank)
        self.offline = offline_bank(project, QUARANTINED_DONORS) if include_offline else {}
        self.bank = {**self.offline, **self.reviewed}
        self.source_ground = {}
        self.cleaned_donors = {}
        self.source_donors = None
        self.assets = AssetCatalog() if include_offline else None
        self.cached_observations = {}
        self.keys_by_donor = {}
        for donor, camera in self.bank:
            self.keys_by_donor.setdefault(donor, []).append(camera)

    def get(self, core, ds, fr, box, donor, camname, cam, path, image, roi):
        key = (donor, camname)
        require(donor not in QUARANTINED_DONORS, 'DONOR_QUARANTINED_VISUAL_REVIEW')
        require(key in self.bank, 'SOURCE_MASK_NOT_IN_REVIEW_BANK')
        folder, stored = self.bank[key]
        mask_path = folder / 'recommended' / 'mask_full.png'
        image_sha = sha(path)
        mask_sha = sha(mask_path)
        reviewed = key in self.reviewed
        if reviewed:
            require((*key, image_sha, mask_sha) in self.approved_keys, 'MASK_APPROVAL_HASH_MISMATCH')
        else:
            require(mask_sha == stored['mask_file_sha256'], 'OFFLINE_MASK_HASH_MISMATCH')
        require(stored['source_box'] == box and stored['source_image_sha256'] == image_sha
                and stored['camera_calibration'] == {k: cam[k] for k in ('K', 'R', 't')},
                'CACHED_DONOR_CHANGED')
        if key in self.memo:
            return self.memo[key]

        h, w = image.shape[:2]
        points, _ = ai.lidar_candidates(core, ds, fr, box, cam, roi, w, h)
        require(len(points) >= 2, 'SOURCE_INSUFFICIENT_VISIBLE_POINTS')
        qc = source_occlusion_qc(box, cam, roi, fr['boxes'], w, h)
        if not reviewed:
            require(qc['source_occlusion_proxy_fraction'] <= .04, 'SOURCE_OCCLUDED_CUBOID_ESTIMATE')
        mask = ai.load_mask(mask_path, (h, w))
        require(mask is not None and mask.any(), 'EMPTY_OR_INVALID_SOURCE_MASK')
        qc.update(ai.mask_metrics(mask, None, roi, points))
        require(qc['foreground_pixels'] >= 32
                and qc['fraction_outside_projected_roi'] <= (.15 if reviewed else .025)
                and qc['lidar_candidate_coverage'] >= (.65 if reviewed else .85), 'SOURCE_MASK_QC_FAILED')
        qc.update(source_shape_qc(mask, roi, box['label']))
        # Production annotations carry a nuScenes token. Geometry-only callers
        # and fixtures can use the renderer without source contact estimation.
        contacts = None
        if box.get('ann'):
            from p2_ground import GroundContact
            fid = donor.rsplit('#', 1)[0]
            if fid not in self.source_ground:
                cloud = core.read_pts(ds, fr)
                ground = core.ground(ds, fr, cloud, fr['boxes'], use_map=False)
                self.source_ground[fid] = GroundContact(core, ds, fr, cloud, ground)
            plane = self.source_ground[fid].surface(box)[0]
            contacts = (source_wheel_contacts(box, cam, mask, plane) if box['label'] in WHEELED
                        else source_base_contacts(box, cam, mask, plane))
        method = ('VERIFIED_BANK_' if reviewed else 'OFFLINE_REVIEW_ONLY_') + stored['recommended_method']
        result = (mask, {'method': method, 'source_mask_qc': qc, 'source_wheel_contacts': contacts,
                         'source_review': 'HUMAN_APPROVED' if reviewed else 'OFFLINE_QC_REVIEW_ONLY',
                         'source_image_sha256': image_sha, 'mask_sha256': array_hash(mask)})
        self.memo[key] = result
        return result


class SavedMasks(Masks):
    pass


def donor_vehicle_returns(donor, views, source_ground):
    """Remove only measured road returns independently outside the donor silhouette."""
    points = donor['pts']
    box = donor['box']
    if not views or source_ground is None or not box.get('ann'):
        return points
    plane, _, p80 = source_ground.surface(box)
    center = np.array([box['x'],box['y']])
    xy = points[:,:2]-center
    local_z = points[:,2] - (xy @ plane[:2] + plane[2])
    # Leave enough margin for normal ground-measurement noise.
    floor = np.abs(local_z) <= np.clip(2.5*p80, .04, .075)
    near = np.flatnonzero(floor)
    if not len(near):
        return points
    background = np.zeros(len(near),bool)
    protected = np.zeros(len(near),bool)
    for _, cam, _, _, mask, _ in views:
        camera = m.camera_xyz(points[near],cam)
        inside = np.flatnonzero(camera[:,2] > 1.)
        pixels = np.rint(m.uv(camera[inside],cam)).astype(int)
        height,width = mask.shape
        valid = np.all((pixels >= [2,2]) & (pixels < [width-2,height-2]), axis=1)
        inside = inside[valid]
        x,y = pixels[valid].T
        # Preserve the donor boundary, including any uncertain wheel-edge points.
        exterior = cv2.dilate(mask.astype(np.uint8),np.ones((5,5),np.uint8))
        fg = exterior[y,x] != 0
        protected[inside[fg]] = True
        background[inside[~fg]] = True
    keep = np.ones(len(points),bool)
    keep[near[background & ~protected]] = False
    return points[keep]



def prepare_saved_views(provider, core, ds, source, srcbox, did):
    """Validate exact source assets and reuse them across placement requests."""
    views, errors = [], []
    for name in provider.keys_by_donor.get(did, []):
        try:
            cam = source['cams'][name]
            path = core._abs(ds, cam['path'])
            folder, record = provider.bank[did, name]
            mask_path = folder / 'recommended' / 'mask_full.png'
            stamp = (path.stat().st_size, path.stat().st_mtime_ns,
                     mask_path.stat().st_size, mask_path.stat().st_mtime_ns)
            cached = provider.prepared.get((did, name))
            if cached is not None and cached[0] == stamp and cached[1] == srcbox and cached[2] == cam:
                view = cached[3]
            else:
                provider.memo.pop((did, name), None)
                im = rgb(path)
                h, w = im.shape[:2]
                pr = m.project(srcbox, cam, w, h, True)
                require(pr and min(pr['roi'][2]-pr['roi'][0], pr['roi'][3]-pr['roi'][1]) >= 12,
                        'SOURCE_NOT_FULLY_VISIBLE_OR_SMALL')
                mask, meta = provider.get(core, ds, source, srcbox, did, name, cam, path, im, pr['roi'])
                view = (name, cam, im, pr, mask, meta)
                provider.prepared[did, name] = (stamp, srcbox, cam, view)
            views.append(view)
        except (KeyError, ValueError, TypeError, OSError) as exc:
            errors.append(did + ' / ' + name + ': ' + str(exc))
    return views, errors


def cached_observation(provider, core, ds, source, row):
    key = row['donor_id'], row['camera']
    if key in provider.cached_observations:
        return provider.cached_observations[key]
    folder, record = provider.bank[key]
    cam = source['cams'][row['camera']]
    path = core._abs(ds, cam['path'])
    mask_path = folder/'recommended'/'mask_full.png'
    tags = row['source_validation']
    require(record['source_box']==row['box'] and record['camera_calibration']==row['calibration']
            and {k:cam[k] for k in ('K','R','t')}==row['calibration']
            and sha(path)==record['source_image_sha256']==tags['source_image_sha256']
            and sha(mask_path)==record['mask_file_sha256'], 'CACHED_DONOR_CHANGED')
    rgb_path=provider.assets.root/row['rgb_crop']
    crop_mask=provider.assets.root/row['mask_crop']
    require(sha(rgb_path)==row['rgb_crop_sha256'] and sha(crop_mask)==row['mask_crop_sha256'],
            'MULTIVIEW_CROP_HASH_MISMATCH')
    w,h=row['image_size'];x,y,x2,y2=row['crop_xyxy']
    require(0<=x<x2<=w and 0<=y<y2<=h,'MULTIVIEW_CROP_OUTSIDE_IMAGE')
    image=np.zeros((h,w,3),np.uint8)
    image[y:y2,x:x2]=rgb(rgb_path)
    mask=np.zeros((h,w),bool)
    with Image.open(crop_mask) as cutout:
        mask[y:y2,x:x2]=np.asarray(cutout.convert('L'))>0
    require(array_hash(mask)==tags['mask_sha256'],'MULTIVIEW_MASK_HASH_MISMATCH')
    projection=m.project(row['box'],cam,w,h,True)
    require(projection is not None,'SOURCE_NOT_FULLY_VISIBLE_OR_SMALL')
    result=(row['camera'],cam,image,projection,mask,tags)
    provider.cached_observations[key]=result
    return result


def prepare_asset_views(provider, core, ds, source, srcbox, did):
    views, errors = prepare_saved_views(provider, core, ds, source, srcbox, did)
    if not provider.assets:
        return views, errors
    key = track_key(source.get('group'),srcbox)
    enriched = []
    for name,cam,image,projection,mask,meta in views:
        enriched.append((name,cam,image,projection,mask,dict(meta,source_observation_id=did,
                          source_instance_token=srcbox.get('inst'))))
    for row in provider.assets.matches(source.get('group'),srcbox):
        alt=row['donor_id'];name=row['camera']
        if alt==did or (alt,name) not in provider.bank or alt in QUARANTINED_DONORS:
            continue
        fid,idx=alt.rsplit('#',1)
        try:
            frame=ds['frames'][fid]
            observation=frame['boxes'][int(idx)]
            require(frame.get('source','real')=='real' and daylight(frame)
                    and key is not None and track_key(frame.get('group'),observation)==key
                    and row['instance_token']==srcbox.get('inst') and observation==row['box'],
                    'MULTIVIEW_OBSERVATION_IDENTITY_MISMATCH')
            name,cam,image,projection,mask,meta=cached_observation(provider,core,ds,frame,row)
            aligned=camera_in_anchor(observation,cam,srcbox)
            enriched.append((name,aligned,image,projection,mask,dict(meta,source_observation_id=alt,
                              source_instance_token=row['instance_token'],source_scene=row['scene'],
                              source_observation_box=observation)))
        except (KeyError,IndexError,ValueError,TypeError,OSError) as exc:
            errors.append(f'{alt} / {name}: {exc}')
    return enriched, errors


# These are review-only approximations. 3D bounding volumes are not exact
# meshes; do not infer physical visibility from LiDAR point count alone.
DEPTH_MARGIN = .15
RESOLVED = {'RENDERED_REVIEW_ONLY', 'FULLY_OCCLUDED_ESTIMATED'}

def source_shape_qc(mask, roi, label="car"):
    """Conservative fragment screening, before any target occlusion.
    Thresholds are proposed review heuristics, not learned quality scores.
    """
    x1,y1,x2,y2=roi
    cut=mask[y1:y2,x1:x2]; yy,xx=np.where(cut)
    require(len(xx)>0,'EMPTY_SOURCE_MASK_IN_ROI')
    W,H=cut.shape[1],cut.shape[0]
    span_x=float((xx.max()-xx.min()+1)/max(1,W));span_y=float((yy.max()-yy.min()+1)/max(1,H))
    fill=float(cut.mean())
    _,_,stats,_=cv2.connectedComponentsWithStats(cut.astype(np.uint8),connectivity=8)
    largest=float(stats[1:,cv2.CC_STAT_AREA].max()/len(xx))
    # Require substantial body support across left/middle/right, rather than
    # passing a thin diagonal fragment just because its bounding box is large.
    body=cut[round(.25*H):max(round(.25*H)+1,round(.85*H)),:]
    strips=[part for part in np.array_split(body,3,axis=1) if part.size]
    body_min=min(float(v.mean()) for v in strips)
    # Check the lower half too: an isolated roof/upper slice is not a car.
    lower=cut[H//2:,:];lower_fill=float(lower.mean())
    if label == 'car':
        complete = span_x>=.78 and span_y>=.75 and fill>=.30 and largest>=.95 and body_min>=.22 and lower_fill>=.25
    else:
        slim = label in {'pedestrian','bicycle','motorcycle','traffic_cone'}
        complete = (span_x >= (.42 if slim else .67) and span_y >= .68 and
                    fill >= (.12 if slim else .25) and largest >= (.88 if slim else .94))
    require(complete,'SOURCE_MASK_INCOMPLETE_SILHOUETTE')
    return {'source_mask_span_x':span_x,'source_mask_span_y':span_y,'source_mask_roi_fill':fill,
            'source_mask_largest_component':largest,'source_mask_body_strip_min':body_min,'source_mask_lower_fill':lower_fill}


def detection_shape_qc(mask,roi):
    x1,y1,x2,y2=roi;cut=mask[y1:y2,x1:x2]; yy,xx=np.where(cut)
    require(len(xx)>0,'SOURCE_MASK_MISSES_DETECTION')
    sx=(xx.max()-xx.min()+1)/max(1,x2-x1);sy=(yy.max()-yy.min()+1)/max(1,y2-y1)
    require(sx>=.85 and sy>=.80 and cut.mean()>=.40,'SOURCE_MASK_INCOMPLETE_YOLO_BOX')
    return {'source_detection_span_x':float(sx),'source_detection_span_y':float(sy),'source_detection_fill':float(cut.mean())}


def source_occlusion_qc(box,cam,roi,others,w,h):
    """Reject a donor view likely already occluded in the original camera.
    Sample actual rays through projected OBB; no invented hidden RGB.
    """
    x1,y1,x2,y2=roi
    xs=np.linspace(x1+.5,x2-.5,32);ys=np.linspace(y1+.5,y2-.5,24)
    xx,yy=np.meshgrid(xs,ys);xy=np.c_[xx.ravel(),yy.ravel()]
    origin,dirs=rays(cam,xy);dep=box_ray_depth(origin,dirs,box);valid=np.isfinite(dep)
    require(int(valid.sum())>=24,'SOURCE_TOO_FEW_CUBOID_RAYS')
    covered=np.zeros(len(dep),bool)
    for other in others:
        if other is box or other==box:continue
        if box.get('ann') and other.get('ann')==box['ann']:continue
        pr=projection(other,cam,w,h)
        if not pr or not m.intersect(roi,pr['roi']):continue
        z=box_ray_depth(origin,dirs,other);covered|=valid & (z+DEPTH_MARGIN<dep)
    frac=float(covered.sum()/valid.sum())
    require(frac<=.12,'SOURCE_OCCLUDED_CUBOID_ESTIMATE')
    return {'source_occlusion_proxy_fraction':frac}


def rays(cam, xy):
    K=np.asarray(cam['K'],dtype=float);R=np.asarray(cam['R'],dtype=float);t=np.asarray(cam['t'],dtype=float)
    q=np.column_stack((xy,np.ones(len(xy)))) @ np.linalg.inv(K).T
    q=q/q[:,2,None]
    return -t @ R, q @ R


def box_ray_depth(origin, dirs, box):
    """Ray/OBB slab intersection: depth is camera z, not LiDAR distance."""
    c,s=math.cos(box['yaw']),math.sin(box['yaw']);Q=np.array([[c,-s,0],[s,c,0],[0,0,1.]])
    o=(origin-np.array([box['x'],box['y'],box['z']]))@Q
    v=dirs@Q;h=np.array([box['length'],box['width'],box['height']])/2
    parallel=np.abs(v)<1e-10
    den=np.where(parallel,1.,v)
    a=(-h-o)/den;b=(h-o)/den
    lo=np.minimum(a,b);hi=np.maximum(a,b)
    lo=np.where(parallel,-np.inf,lo);hi=np.where(parallel,np.inf,hi)
    valid_parallel=~np.any(parallel & (np.abs(o)>h+1e-7),axis=1)
    enter=np.maximum(lo.max(axis=1),1.);leave=hi.min(axis=1)
    hit=valid_parallel&(leave>=enter)
    return np.where(hit,enter,np.inf)


def lower_contour_ground(box, cam, mask, plane):
    left, top, right, bottom = m.mask_box(mask)
    cols = np.arange(left, right)
    cut = mask[top:bottom, left:right]
    present = cut.any(axis=0)
    pixels = np.c_[cols[present], bottom - 1 - cut[::-1, present].argmax(axis=0)]
    origin, dirs = rays(cam, pixels)
    center = np.array([box['x'], box['y']])
    slope = np.array(plane[:2])
    dz = dirs[:, 2] - dirs[:, :2] @ slope
    depth = np.divide(plane[2] + (origin[:2]-center) @ slope - origin[2], dz,
                      out=np.full(len(dz), -1.), where=np.abs(dz) > 1e-8)
    xyz = origin + depth[:, None] * dirs
    c, s = math.cos(box['yaw']), math.sin(box['yaw'])
    local = (xyz[:, :2]-center) @ np.array([[c, -s], [s, c]])
    valid = (depth > 1.) & (np.abs(xyz[:, 2] - (box['z']-box['height']/2)) <= .26)
    return pixels,xyz,local,valid


def source_base_contacts(box, cam, mask, plane):
    pixels,xyz,local,valid = lower_contour_ground(box,cam,mask,plane)
    fractions = np.abs(local) / [box['length'], box['width']]
    ids = np.flatnonzero(valid & (fractions <= [.52,.55]).all(axis=1))
    require(len(ids) >= 2, 'SOURCE_BASE_CONTACT_UNRESOLVED')
    i = ids[np.linalg.norm(fractions[ids],axis=1).argmin()]
    return [{'pixel':pixels[i].tolist(),'xy_local_m':local[i].tolist(),
             'z_relative_to_box_m':float(xyz[i,2]-box['z'])}]


def source_wheel_contacts(box, cam, mask, plane):
    pixels,xyz,local,valid = lower_contour_ground(box,cam,mask,plane)
    fractions = np.abs(local) / [box['length'], box['width']]
    two_wheeler = box['label'] in {'bicycle','motorcycle'}
    # A two-wheeler has one narrow tire per axle, potentially just one
    # calibrated mask column at source resolution. Its tires are near center.
    valid &= ((fractions[:, 0] >= .18) & (fractions[:, 0] <= .50)
              & (fractions[:, 1] >= (0. if two_wheeler else .20)) & (fractions[:, 1] <= .55))
    contacts = []
    for axle in (-1, 1):
        for side in ((0,) if two_wheeler else (-1, 1)):
            region = valid & (axle*local[:, 0] > 0)
            if side:
                region &= side*local[:, 1] > 0
            group = np.flatnonzero(region)
            if len(group) < (1 if two_wheeler else 2):
                continue
            score = np.linalg.norm((fractions[group]-[.31, 0. if two_wheeler else .42])/[.16, .18], axis=1)
            i = group[score.argmin()]
            contacts.append({'pixel': pixels[i].tolist(), 'xy_local_m': local[i].tolist(),
                             'z_relative_to_box_m': float(xyz[i, 2]-box['z'])})
    require(contacts, 'SOURCE_WHEEL_CONTACT_UNRESOLVED')
    return contacts


def road_appearance_qc(target, cam, box, plane):
    """Use calibrated original RGB to reject a strong vegetation footprint."""
    h, w = target.shape[:2]
    c, s = math.cos(box['yaw']), math.sin(box['yaw'])
    center = np.array([box['x'], box['y']])
    wheel_track = np.array([(x,y) for x in np.linspace(-.42,.42,15)
                            for y in np.linspace(-.46,.46,7)])
    offsets = (wheel_track * [box['length'],box['width']]) @ np.array([[c,s],[-s,c]])
    xyz = np.c_[center+offsets, offsets @ np.asarray(plane[:2]) + plane[2]]
    pixels, _ = m.projected_points(xyz, cam, w, h)
    if len(pixels) < 16:
        return
    r,g,b = target[pixels[:, 1], pixels[:, 0], :].astype(np.int16).T
    vegetation = (g-r > 7) & (g-b > 12) & (10*g > 11*r)
    require(float(vegetation.mean()) <= .15, 'TARGET_FOOTPRINT_VEGETATION')

def transform_wheel_contacts(box,local,contacts):
    c,s = math.cos(box['yaw']),math.sin(box['yaw'])
    xy = local @ np.array([[c,s],[-s,c]]) + [box['x'],box['y']]
    z = box['z'] + np.array([row['z_relative_to_box_m'] for row in contacts])
    return np.c_[xy,z]


def validate_wheel_contacts(box, cam, A, contacts, image_size):
    """Compare rigidly transformed source contacts, road, and warped silhouette."""
    if contacts is None:
        return None
    plane = box['p2_ground']['plane_relative_center']
    local = np.array([q['xy_local_m'] for q in contacts])
    c, s = math.cos(box['yaw']), math.sin(box['yaw'])
    xyz = transform_wheel_contacts(box,local,contacts)
    offsets = xyz[:,:2] - [box['x'],box['y']]
    road_z = offsets @ np.array(plane[:2]) + plane[2]
    gap = xyz[:,2]-road_z
    qcam = m.camera_xyz(xyz, cam)
    qroad = m.camera_xyz(np.c_[xyz[:, :2], road_z], cam)
    require(np.all(qcam[:, 2] > 1.) and np.all(qroad[:, 2] > 1.), 'TARGET_WHEEL_BEHIND_CAMERA')
    uv = m.uv(qcam, cam)
    on_road = m.uv(qroad, cam)
    warped = np.c_[[q['pixel'] for q in contacts], np.ones(len(contacts))] @ A.T
    err = np.linalg.norm(warped-uv, axis=1)
    road_error = np.linalg.norm(warped-on_road, axis=1)
    w, h = image_size
    visible = (warped[:, 0] >= 0) & (warped[:, 0] < w) & (warped[:, 1] >= 0) & (warped[:, 1] < h)
    require(visible.any(), 'TARGET_WHEEL_CONTACT_OUTSIDE_FRAME')
    # For a side/three-quarter view, a fitted point at one wheel cannot
    # establish that the other axle touches the road.
    bearing = m.view(box, cam)
    support_axles = np.sign(local[visible, 0])
    side = (0. if box.get('label') in {'bicycle','motorcycle'} else .42) * box['width'] * np.sign(math.sin(bearing))
    axle_offsets = np.array([[-.31*box['length'],side], [.31*box['length'],side]])
    axle_offsets = axle_offsets @ np.array([[c,s],[-s,c]])
    axle_road = axle_offsets @ np.array(plane[:2]) + plane[2]
    axle_xyz = np.c_[axle_offsets + [box['x'],box['y']], axle_road]
    axle_cam = m.camera_xyz(axle_xyz, cam)
    if box.get('label','car') in TWO_AXLES_EXPECTED and abs(math.sin(bearing)) >= .35 and np.all(axle_cam[:,2] > 1.):
        axle_uv = m.uv(axle_cam, cam)
        both_in_frame = np.all((axle_uv >= [0,0]) & (axle_uv < [w,h]))
        if both_in_frame:
            require(support_axles.min() < 0 < support_axles.max(), 'TARGET_WHEEL_CONTACT_NEEDS_BOTH_AXLES')
    require(np.all((gap >= -.04) & (gap <= .04)), 'TARGET_WHEEL_FLOATING_OR_SINKING')
    require(np.all(err[visible] <= 4.) and np.all(road_error[visible] <= 4.),
            'TARGET_PROJECTED_WHEEL_CONTACT_MISMATCH')
    return {'estimated_contacts': len(contacts), 'contacts_in_frame': int(visible.sum()),
            'axles_in_frame': len(np.unique(support_axles)),
            'min_gap_m': float(gap.min()), 'max_gap_m': float(gap.max()),
            'max_affine_error_px': float(err.max()), 'max_road_error_px': float(road_error.max())}


def target_depth(cam,box,xy):
    origin,dirs=rays(cam,xy)
    dep=box_ray_depth(origin,dirs,box);missing=~np.isfinite(dep)
    # A small affine mismatch at the silhouette is possible. Use the near
    # plane of the cuboid there (conservative against false occlusion), log it.
    zmin=max(1.,float(m.camera_xyz(m.xyz(box),cam)[:,2].min()))
    dep[missing]=zmin
    return dep,origin,dirs,int(missing.sum())


def warp_silhouette(target, rgb_source, mask_source, affine):
    """Warp only the source cutout and its projected destination window."""
    h, w = target.shape[:2]
    sx, sy, sr, sb = m.mask_box(mask_source)
    corners = np.array([[sx, sy], [sr, sy], [sr, sb], [sx, sb]])
    projected = corners @ affine[:, :2].T + affine[:, 2]
    left, top = np.maximum(np.floor(projected.min(axis=0)).astype(int) - 2, [0, 0])
    right, bottom = np.minimum(np.ceil(projected.max(axis=0)).astype(int) + 2, [w, h])
    require(left < right and top < bottom, 'EMPTY_TARGET_MASK')
    transform = affine.copy()
    transform[:, 2] += affine[:, :2] @ [sx, sy] - [left, top]
    colors, alpha = m.warp(rgb_source[sy:sb, sx:sr], mask_source[sy:sb, sx:sr],
                          transform, (right-left, bottom-top))
    region = np.s_[top:bottom, left:right]
    mask = np.zeros((h, w), bool)
    mask[region] = alpha >= .5
    return mask, region, m.compose(target[region], colors, alpha)


def contact_shadows(target, after, cam, resolved, original_boxes, obstacles):
    """Apply a soft underbody contact shadow to measured road support."""
    h, w = target.shape[:2]
    shadow = np.zeros((h, w), np.float32)
    vehicles = np.zeros((h, w), bool)
    for rec, visible in resolved:
        vehicles |= visible
        contact = rec.get('target_wheel_contact')
        if not contact or not contact['contacts_in_frame'] or not visible.any():
            continue
        box = rec['box']
        ground = box.get('p2_ground') or rec['fixed_ground']
        c, s = math.cos(box['yaw']), math.sin(box['yaw'])
        center = np.array([box['x'], box['y']])
        tire_area = np.array([[-.42, -.45], [.42, -.45], [.42, .45], [-.42, .45]])
        offsets = (tire_area * [box['length'], box['width']]) @ np.array([[c, s], [-s, c]])
        coeffs = np.asarray(ground['plane_relative_center'])
        points = np.c_[center + offsets, offsets @ coeffs[:2] + coeffs[2]]
        qcam = m.camera_xyz(points, cam)
        if (qcam[:, 2] <= 1.).any():
            continue
        projected = m.uv(qcam, cam)
        low = np.maximum(np.floor(projected.min(axis=0)).astype(int) - 1, [0, 0])
        high = np.minimum(np.ceil(projected.max(axis=0)).astype(int) + 2, [w, h])
        extent = high-low
        if (extent < 3).any():
            continue
        tile = np.zeros((extent[1], extent[0]), np.uint8)
        cv2.fillConvexPoly(tile, np.rint(projected-low).astype(np.int32), 1)
        yy, xx = np.nonzero(tile)
        xy = np.c_[xx+low[0], yy+low[1]]
        origin, directions = rays(cam, xy)
        divisor = directions[:, 2] - directions[:, :2] @ coeffs[:2]
        depth = np.divide(coeffs[2] + (origin[:2]-center) @ coeffs[:2] - origin[2], divisor,
                          out=np.full(len(xy), np.inf), where=np.abs(divisor) > 1e-8)
        protected = ~np.isfinite(depth) | (depth < 1.)
        bounds = [*low, *high]
        for other in original_boxes:
            pr = projection(other, cam, w, h)
            if pr and m.intersect(bounds, pr['roi']):
                protected |= box_ray_depth(origin, directions, other) < depth + DEPTH_MARGIN
        # Unknown foreground receives the same conservative protection used
        # for RGB. A nearby projected return protects its immediate pixels.
        near_xy, z = m.projected_points(obstacles, cam, w, h)
        near = (z < qcam[:, 2].max()) & np.all(near_xy >= low, axis=1) & np.all(near_xy < high, axis=1)
        occupied = np.zeros(tile.shape, np.uint8)
        foreground = near_xy[near]-low
        occupied[foreground[:, 1], foreground[:, 0]] = 1
        occupied = cv2.dilate(occupied, np.ones((5, 5), np.uint8))
        protected |= occupied[yy, xx] > 0
        # Soft diffuse contact only. Its opacity follows the observed floor
        # luminance, with no shift along an unobserved sun direction.
        region = np.s_[low[1]:high[1], low[0]:high[0]]
        light = np.mean(target[region][yy, xx], axis=1) / 255
        soft = cv2.distanceTransform(tile, cv2.DIST_L2, 3)
        radius = max(2., .16*float(np.min(extent)))
        opacity = np.clip(soft[yy, xx] / radius, 0., 1.) * np.minimum(.32, .12+.50*light)
        opacity[protected] = 0
        shadow[xy[:, 1], xy[:, 0]] = np.maximum(shadow[xy[:, 1], xy[:, 0]], opacity)
    shadow[vehicles] = 0
    mask = shadow > 0
    if mask.any():
        after[mask] = np.rint(target[mask] * (1-shadow[mask, None])).astype(np.uint8)
        mask &= np.any(after != target, axis=2)
    return mask


def composite(target,cam,box,tpr,others,original_obstacles,obj,src_rgb,src_mask,A):
    h,w=target.shape[:2];roi=tpr['roi'];require(m.area(roi)>=32,'TARGET_ROI_TOO_SMALL')
    mask, region, warped = warp_silhouette(target, src_rgb, src_mask, A)
    require(mask.sum()>=32,'EMPTY_TARGET_MASK')
    x1,y1,x2,y2=roi;outside=mask.copy();outside[y1:y2,x1:x2]=False
    require(outside.sum()<=.02*mask.sum(),'TARGET_MASK_OUTSIDE_CUBOID_ROI')
    # Keep the prior geometry/point coverage gate on the unoccluded silhouette.
    xy,_=m.projected_points(obj,cam,w,h);require(len(xy)>=3,'TARGET_TOO_FEW_PROJECTED_POINTS')
    projected_count=len(xy);coverage=float(mask[xy[:,1],xy[:,0]].mean());require(coverage>=.85,'TARGET_POINT_MASK_COVERAGE_BELOW_85_PERCENT')
    visible,metrics=clip_foreground(target,cam,box,tpr,others,original_obstacles,mask)
    out=target.copy()
    out[region][visible[region]]=warped[visible[region]]
    return out,visible,dict(metrics,point_mask_coverage=coverage,projected_points=projected_count)


def clip_foreground(target,cam,box,tpr,others,original_obstacles,mask,triangle_depth=None):
    full_pixels=int(mask.sum());full_bbox=m.mask_box(mask)
    h,w=target.shape[:2]
    yy,xx=np.where(mask);pixel_xy=np.column_stack((xx,yy))
    if triangle_depth is None:
        depth,origin,directions,miss=target_depth(cam,box,pixel_xy)
    else:
        origin,directions=rays(cam,pixel_xy)
        depth=triangle_depth[yy,xx]
        miss=0
    covered=np.zeros(len(xx),bool);occluders=[]
    # An overlapping projected rectangle is NOT a collision or proof of occlusion.
    # Compare camera rays with foreground real cuboids only. Synthetic objects
    # use their actual warped silhouettes in the per-camera z-buffer below.
    for other in others:
        if other.get('synthetic'):continue
        pr=projection(other,cam,w,h)
        if not pr or m.intersect(full_bbox,pr['roi'])==0 or pr['zmin']>=tpr['zmax']:continue
        u,v,U,V=pr['roi'];ids=np.flatnonzero((xx>=u)&(xx<U)&(yy>=v)&(yy<V))
        if not len(ids):continue
        z=box_ray_depth(origin,directions[ids],other)
        occ=z+DEPTH_MARGIN<depth[ids]
        if occ.any():
            covered[ids[occ]]=True
            occluders.append({'label':other.get('label','unknown'),'ann':other.get('ann'),'pixels':int(occ.sum())})
    visible=mask.copy();visible[yy[covered],xx[covered]]=False
    # Preserve real foreground pixels. Sparse closer points not explained by
    # an annotated foreground volume are still an unresolved occlusion, NOT
    # evidence to paint over the scene or silently invent a silhouette.
    xy,z=m.projected_points(original_obstacles,cam,w,h);near=z<tpr['zmin']-.5
    require(not np.any(visible[xy[near,1],xy[near,0]]),'UNRESOLVED_NEARER_LIDAR_FOREGROUND')
    # Compose only within the binary visible silhouette; no ghost alpha on
    # protected real foreground or the outside of the source object.
    return visible,{
        'full_mask_pixels':full_pixels,'full_bbox_xyxy':full_bbox,'real_occluded_pixels':int(covered.sum()),
        'real_occluders':occluders,'target_ray_miss_pixels':miss,'bbox_xyxy':m.mask_box(visible),'mask_pixels':int(visible.sum())}


def fit_saved_pair(target,cam,box,pr,others,obstacles,obj,srcbox,views,occupied=None):
    """Choose a complete source layer; resolve synthetic occlusion separately."""
    opts=[];errors=[]
    for name,scam,im,spr,mask,meta in views:
        try:
            qc=source_shape_qc(mask,spr['roi'],box['label'])
            A,q=geometry(srcbox,scam,spr,box,cam,pr,meta.get('source_wheel_contacts'))
            opts.append((q['view_delta_deg'],q['corner_rmse_px'],name,im,mask,meta,A,{**q,**qc}))
        except ValueError as e:errors.append(name+': '+str(e))
    opts.sort(key=lambda x:(x[0],x[1],x[2]))
    for _,_,name,im,mask,meta,A,q in opts:
        try:
            contact = validate_wheel_contacts(box, cam, A, meta.get('source_wheel_contacts'),
                                              (target.shape[1], target.shape[0]))
            after,mask,metrics=composite(target,cam,box,pr,others,obstacles,obj,im,mask,A)
            return after,mask,dict(source_camera=name,source_box=srcbox,**q,**meta,**metrics,
                                   target_wheel_contact=contact)
        except ValueError as e:errors.append(name+': '+str(e))
    raise ValueError('NO_COMPATIBLE_RGB_FIT: '+('; '.join(errors) or 'NO_VERIFIED_SAVED_MASK'))


# Màu nền theo lớp cho mô hình 3D không có texture (lưới của mesh.py hoặc .obj người dùng); tô bóng Lambert ở fit_mesh.
# ponytail: một màu cho cả vật; texture thật chỉ có ở GLB (buffalo, cow qua animal_donors).
MESH_RGB = {'buffalo': (81, 71, 60), 'cow': (163, 132, 103), 'dog': (122, 92, 62), 'goat': (186, 176, 158),
            'deer': (139, 101, 66), 'tire': (34, 34, 37), 'cargo_box': (176, 136, 90), 'branch': (92, 72, 50),
            'vendor_cart': (150, 152, 158), 'motorcycle_cargo': (62, 62, 72)}


def fit_mesh(target, cam, box, pr, others, obstacles, points):
    """Rasterize the same triangle surface used by the P1 LiDAR ray caster."""
    import mesh
    from animal_donors import animal_asset, animal_geometry
    name = box['mesh']
    require(box['donor'] == 'mesh:'+name and box['label'] == name, 'MESH_IDENTITY_MISMATCH')
    asset = animal_asset(name)
    vertices, faces = animal_geometry(name) if asset else mesh.get(name)
    require(np.allclose(np.ptp(vertices,axis=0),[box['length'],box['width'],box['height']]),
            'MESH_DIMENSIONS_MISMATCH')
    c,s = math.cos(box['yaw']),math.sin(box['yaw'])
    world = vertices @ np.array([[c,s,0.],[-s,c,0.],[0.,0.,1.]])
    world += [box['x'],box['y'],box['z']-box['height']/2]
    camera = m.camera_xyz(world,cam)
    require(np.all(camera[:,2]>1.),'TARGET_CROSSES_NEAR_PLANE')
    h,w = target.shape[:2]
    if asset:
        from phase2b_raster import pose_matrix, render
        colors,zbuf,_ = render(asset,pose_matrix(box),cam,target)
    else:
        uv = m.uv(camera,cam)
        zbuf = np.full((h,w), np.inf, np.float32)
        colors = np.zeros_like(target)
        base = np.array(MESH_RGB.get(name, MESH_RGB['cow']), float)
        light=np.array([-.36,.48,.8])
        for face in faces:
            xy = uv[face]
            lo = np.maximum(np.floor(xy.min(axis=0)).astype(int),[0,0])
            hi = np.minimum(np.ceil(xy.max(axis=0)).astype(int)+1,[w,h])
            if np.any(lo>=hi):
                continue
            a,b = xy[1]-xy[0],xy[2]-xy[0]
            det = a[0]*b[1]-a[1]*b[0]
            if abs(det)<1e-8:
                continue
            yy,xx = np.ogrid[lo[1]:hi[1],lo[0]:hi[0]]
            u = ((xx-xy[0,0])*b[1]-(yy-xy[0,1])*b[0])/det
            v = (a[0]*(yy-xy[0,1])-a[1]*(xx-xy[0,0]))/det
            inside = (u>=0)&(v>=0)&(u+v<=1)
            if not inside.any():
                continue
            inv = 1/camera[face,2]
            depth = 1/((1-u[inside]-v[inside])*inv[0] + u[inside]*inv[1] + v[inside]*inv[2])
            sy,sx = np.nonzero(inside)
            sy,sx = sy+lo[1],sx+lo[0]
            win = depth < zbuf[sy,sx]
            normal = np.cross(world[face[1]]-world[face[0]],world[face[2]]-world[face[0]])
            strength = .60 + .40*abs(float(normal @ light))/max(1e-12,np.linalg.norm(normal))
            zbuf[sy[win],sx[win]]=depth[win]
            colors[sy[win],sx[win]]=np.rint(base*strength).astype(np.uint8)
    mask=np.isfinite(zbuf)
    require(mask.sum()>=32,'EMPTY_TARGET_MESH_MASK')
    xy,_=m.projected_points(points,cam,w,h)
    require(len(xy)>=3,'TARGET_TOO_FEW_PROJECTED_POINTS')
    support=cv2.dilate(mask.astype(np.uint8),np.ones((3,3),np.uint8))
    coverage=float(support[xy[:,1],xy[:,0]].mean())
    require(coverage>=.85,'TARGET_POINT_MASK_COVERAGE_BELOW_85_PERCENT')
    visible,stats=clip_foreground(target,cam,box,pr,others,obstacles,mask,zbuf)
    out=target.copy()
    out[visible]=colors[visible]
    return out,visible,dict(stats,method='MESH_3D_REVIEW_ONLY',point_mask_coverage=coverage,
                            projected_points=len(xy),_mesh_depth=zbuf,
                            **({"asset":asset.name, "source_asset_sha256":asset.sha256} if asset else {}))



def resolve_camera_layers(target,cam,layers):
    """Order-independent visible masks for the synthetic cars using camera z.
    layers: (record, RGB composited on original target, real-clipped mask).
    Real occlusion uses 3D cuboid proxies, synthetic occlusion uses mask support.
    """
    h,w=target.shape[:2];zbuf=np.full((h,w),np.inf,np.float32);owner=np.full((h,w),-1,np.int32)
    for i,(rec,image,mask) in enumerate(layers):
        triangle_depth = rec.pop('_mesh_depth',None)
        yy,xx=np.where(mask)
        if not len(xx):continue
        if triangle_depth is None:
            depth,_,_,_=target_depth(cam,rec['box'],np.column_stack((xx,yy)))
        else:
            depth=triangle_depth[yy,xx]
        prev=zbuf[yy,xx]
        # Do not silently pick a winner at nearly equal box depths.
        require(not np.any(np.isfinite(prev)&(np.abs(prev-depth)<DEPTH_MARGIN)),'AMBIGUOUS_SYNTHETIC_DEPTH_ORDER')
        win=depth<prev
        zbuf[yy[win],xx[win]]=depth[win];owner[yy[win],xx[win]]=i
    after=target.copy();resolved=[]
    for i,(rec,image,mask) in enumerate(layers):
        visible=owner==i;count=int(visible.sum());full=rec['full_mask_pixels']
        removed=int(mask.sum())-count;occ=full-count
        require(0<=count<=int(mask.sum())<=full and full>0,'OCCLUSION_COUNT_MISMATCH')
        if count:
            require(np.any(np.any(image!=target,axis=2)&visible),'NO_CHANGED_OBJECT_PIXELS')
            after[visible]=image[visible]
        rec.update(status='RENDERED_REVIEW_ONLY' if count else 'FULLY_OCCLUDED_ESTIMATED',
            occluded=bool(occ),occlusion_fraction=float(occ/full),visibility_fraction=float(count/full),
            visibility_status='FULLY_OCCLUDED_ESTIMATED' if not count else ('PARTIALLY_OCCLUDED_ESTIMATED' if occ else 'NO_OCCLUSION_DETECTED'),
            occlusion_basis='CAMERA_RAY_CUBOID_PROXY_AND_SYNTHETIC_MASK_DEPTH_REVIEW_ONLY',
            synthetic_occluded_pixels=removed,mask_pixels=count,bbox_xyxy=m.mask_box(visible))
        resolved.append((rec,visible))
    return after,resolved


def cuboid_overlay(rgb_image, records, cam, include_failed=False, allow_clipped=False):
    """Display-only cuboids. Orange marks occlusion and blue marks LiDAR-only."""
    out=rgb_image.copy();h,w=out.shape[:2]
    thick=max(2,round(w/800));font_scale=max(.45,w/2200)
    for rec in records:
        lidar_only = rec['status']=='NOT_RENDERED' and include_failed and 'roi_xyxy' in rec
        if rec['status'] not in RESOLVED and not lidar_only:
            continue
        q=m.camera_xyz(m.xyz(rec['box']),cam)
        finite=np.isfinite(q).all()
        in_front=q[:,2]>=m.NEAR_PLANE_M
        if lidar_only or allow_clipped:
            if not finite or not in_front.any():
                continue
        else:
            require(finite and np.min(q[:,2])>m.NEAR_PLANE_M,'Invalid rendered cuboid')
        occ=rec.get('occluded',False)
        color=(105,186,255) if lidar_only else (255,174,42) if occ else (65,225,150)
        for i,j in m.EDGES:
            if not (in_front[i] or in_front[j]):
                continue
            start,end=q[i],q[j]
            if not in_front[i]:
                start=m.near_intersection(start,end)
            elif not in_front[j]:
                end=m.near_intersection(start,end)
            a,b=map(tuple,np.rint(m.uv(np.array([start,end]),cam)).astype(int))
            ok,a,b=cv2.clipLine((0,0,w,h),a,b)
            if not ok:continue
            if occ or lidar_only:
                A=np.array(a,float);B=np.array(b,float);length=np.linalg.norm(B-A)
                for start in range(0,int(length)+1,14):
                    if not length:break
                    P=tuple(np.rint(A+(B-A)*start/length).astype(int));Q=tuple(np.rint(A+(B-A)*min(start+8,length)/length).astype(int))
                    cv2.line(out,P,Q,color,thick,cv2.LINE_AA)
            else:
                cv2.line(out,a,b,(12,23,28),thick+2,cv2.LINE_AA);cv2.line(out,a,b,color,thick,cv2.LINE_AA)
        x,y,_,_=rec['roi_xyxy'];label=f"{rec['class']} | P1 #{rec['index']}"
        if lidar_only:label+=' | LiDAR only'
        elif occ:label+=f" | occluded ~{100*rec['occlusion_fraction']:.0f}%"
        (tw,th),base=cv2.getTextSize(label,cv2.FONT_HERSHEY_SIMPLEX,font_scale,thick)
        x=min(max(0,x),max(0,w-tw-8));y=min(h-1,max(th+base+6,y))
        cv2.rectangle(out,(x,y-th-base-6),(min(w-1,x+tw+8),min(h-1,y)),(12,23,28),-1)
        cv2.putText(out,label,(x+4,y-base-3),cv2.FONT_HERSHEY_SIMPLEX,font_scale,color,thick,cv2.LINE_AA)
    return out


def fit_fixed_pair(target, cam, box, ground, pr, others, obstacles, obj, candidates, views):
    """Try the original donor and verified views of the same physical instance."""
    errors = []
    for donor_id, srcbox in candidates:
        compatible = views(donor_id, srcbox)
        if not compatible:
            errors.append(donor_id + ': NO_VERIFIED_SAVED_MASK')
            continue
        if 'error' in ground:
            raise ValueError(ground['error'])
        try:
            out, mask, metrics = fit_saved_pair(target, cam, {**box, 'p2_ground': ground},
                                                pr, others, obstacles, obj, srcbox, compatible)
            return out, mask, {**metrics, 'rgb_donor_id': metrics.get('source_observation_id', donor_id), 'fixed_ground': ground}
        except ValueError as exc:
            errors.append(donor_id + ': ' + str(exc))
    raise ValueError(' | '.join(errors) or 'NO_VERIFIED_SAVED_MASK')


def render(project,bank,threads,job,mask_provider=None,prepared_views=None):
    sys.path.insert(0,str(project));import core
    cv2.setNumThreads(min(4,threads));req=read(job/'input.json');ds={'_root':Path(req['dataset_root'])};fr=req['frame'];boxes=req['boxes'];syn=[(i,b) for i,b in enumerate(boxes) if b.get('synthetic')]
    cloud=np.load(job/'cloud.npy',allow_pickle=False);obst=np.load(job/'obstacles.npy',allow_pickle=False)
    ds['frames'] = req['sources']
    require(array_hash(cloud)==req['points_sha256'],'P1_CLOUD_HASH_MISMATCH')
    fixed_preview = req.get('fixed_preview', False)
    saved_mode=req.get('p2_preflight') is not None
    mask_provider=mask_provider or (SavedMasks(project,bank,threads,include_offline=fixed_preview)
                                    if saved_mode or fixed_preview else Masks(project,bank,threads))
    prepared_views={} if prepared_views is None else prepared_views
    donors_by_instance = {}
    synthetic_points = {}
    if fixed_preview:
        for donor_id in mask_provider.keys_by_donor:
            fid,idx=donor_id.rsplit('#',1)
            source=req['sources'].get(fid)
            if source is None or not daylight(source):
                continue
            srcbox=source['boxes'][int(idx)]
            if srcbox.get('inst'):
                donors_by_instance.setdefault((srcbox['label'], srcbox['inst']), []).append((donor_id, srcbox))
        synthetic_points={index: cloud[core.in_box(cloud, box)] for index,box in syn}

    def views(donor_id,srcbox):
        if donor_id not in prepared_views:
            fid=donor_id.rsplit('#',1)[0]
            prepared_views[donor_id]=prepare_asset_views(mask_provider,core,ds,req['sources'][fid],srcbox,donor_id)[0]
        return prepared_views[donor_id]
    records=[];cameras={};errors=[];annot=[];nvisible=0;nrendered=0;nresolved=0
    for name in CAMERAS:
        if name not in req['cameras']:
            errors.append(name+': MISSING_CALIBRATED_CAMERA')
            for index, box in syn:
                records.append({'index':index, 'object_id':index, 'donor_id':box.get('donor'),
                                'class':box['label'], 'camera':name, 'box':box,
                                'status':'NOT_RENDERED', 'reason':'MISSING_CALIBRATED_CAMERA'})
            nvisible += len(syn)
            continue
        c=req['cameras'][name];cam=c['meta'];before=job/c['original'];target=rgb(before);h,w=target.shape[:2];require(sha(before)==c['sha256'],'CAMERA_HASH_MISMATCH')
        layers=[]
        for index,box in syn:
            rec={'index':index,'object_id':index,'donor_id':box.get('donor'),'class':box['label'],'camera':name,'box':box,'status':'OUT_OF_VIEW'}
            records.append(rec);pr=projection(box,cam,w,h)
            if pr is None:continue
            nvisible+=1;rec['roi_xyxy']=pr['roi'];rec['status']='NOT_RENDERED'
            try:
                require(req['weather']=='none' and daylight(fr) and np.median(target)>=45,'WEATHER_OR_DARK_SCENE_NOT_SUPPORTED')
                require(box['label'] in PHOTO_CLASSES or box.get('mesh'),'UNSUPPORTED_P2_CLASS')
                require(pr['corners'] is not None,'TARGET_CROSSES_NEAR_PLANE')
                obj=cloud[core.in_box(cloud,box)];require(len(obj)==box['n_pts'] and len(obj)>0,'P1_POINT_COUNT_MISMATCH')
                others=list(fr['boxes'])
                if box.get('mesh'):
                    out,mask,metrics=fit_mesh(target,cam,box,pr,others,obst,obj)
                    rec.update(**metrics);layers.append((rec,out,mask))
                    continue
                did=box.get('donor','');fid,idx=did.rsplit('#',1);source=req['sources'][fid];srcbox=source['boxes'][int(idx)]
                require(source.get('source','real')=='real' and srcbox['label']==box['label'] and daylight(source),'UNSUPPORTED_SOURCE')
                require(all(math.isclose(float(box[k]),float(srcbox[k]),abs_tol=1e-5) for k in ('length','width','height')),'P1_DONOR_DIMENSIONS_MISMATCH')
                if fixed_preview:
                    candidates=[(did,srcbox)]
                    # The catalog already aligns temporal views to the original
                    # LiDAR anchor. Keep the pre-existing fallback for uncatalogued classes.
                    catalog = mask_provider.assets
                    catalogued = catalog and any(catalog.matches(source.get('group'),srcbox))
                    if not catalogued:
                        for alt,alt_box in donors_by_instance.get((srcbox['label'], srcbox.get('inst')), ()):
                            if alt != did and all(math.isclose(float(box[k]),float(alt_box[k]),abs_tol=1e-5) for k in ('length','width','height')):
                                candidates.append((alt,alt_box))
                    ground=box.get('p2_ground') or req['fixed_ground'].get(str(index), {'error':'GROUND_EVIDENCE_UNAVAILABLE'})
                    blockers=np.vstack([obst,*[pts for other,pts in synthetic_points.items() if other!=index]])
                    out,mask,metrics=fit_fixed_pair(target,cam,box,ground,pr,others,blockers,obj,candidates,views)
                elif saved_mode:
                    out,mask,metrics=fit_saved_pair(target,cam,box,pr,others,obst,obj,srcbox,views(did,srcbox))
                else:
                    opts=[];rejections=[]
                    for sname,scam in source.get('cams',{}).items():
                        try:
                            path=core._abs(ds,scam['path']);im=rgb(path);sh,sw=im.shape[:2]
                            spr=m.project(srcbox,scam,sw,sh,True);require(spr and min(spr['roi'][2]-spr['roi'][0],spr['roi'][3]-spr['roi'][1])>=12,'SOURCE_NOT_FULLY_VISIBLE_OR_SMALL')
                            A,q=geometry(srcbox,scam,spr,box,cam,pr);opts.append((q['view_delta_deg'],q['corner_rmse_px'],sname,scam,path,im,spr,A,q))
                        except (ValueError,OSError,KeyError,TypeError) as e:rejections.append(sname+': '+str(e))
                    require(opts,'NO_COMPATIBLE_SOURCE_VIEW: '+ '; '.join(rejections))
                    opts.sort(key=lambda x:((did,x[2]) not in getattr(mask_provider,'bank',{}),x[0],x[1]));fail=[];chosen=None
                    for _,_,sname,scam,path,im,spr,A,q in opts:
                        try:
                            sm,sourceqc=mask_provider.get(core,ds,source,srcbox,did,sname,scam,path,im,spr['roi'])
                            qc=source_shape_qc(sm,spr['roi'],box['label']);out,mask,metrics=composite(target,cam,box,pr,others,obst,obj,im,sm,A)
                            metrics=dict(source_camera=sname,source_box=srcbox,**q,**qc,**sourceqc,**metrics);chosen=True;break
                        except Exception as e:fail.append(sname+': '+str(e))
                    require(chosen,'NO_COMPATIBLE_RGB_FIT: '+'; '.join(fail))
                rec.update(**metrics);layers.append((rec,out,mask))
            except Exception as e:rec['reason']=str(e);errors.append(f'{name} / {index}: {e}')
        after=target;resolved=[]
        try:after,resolved=resolve_camera_layers(target,cam,layers)
        except ValueError as e:
            errors.append(name+': '+str(e))
            for rec,_,_ in layers:
                rec.pop('_mesh_depth',None);rec['status']='NOT_RENDERED';rec['reason']=str(e)
        changed=any(rec['status']=='RENDERED_REVIEW_ONLY' for rec,mask in resolved)
        for rec,mask in resolved:
            nresolved+=1;nrendered+=int(rec['status']=='RENDERED_REVIEW_ONLY');index=rec['index']
            maskname=f'{name}_{index}_mask.png';Image.fromarray(mask.astype(np.uint8)*255).save(job/maskname);rec['mask']=maskname
            annot.append({'camera':name,'index':index,'object_id':index,'donor_id':rec['donor_id'],'class':rec['class'],'bbox_xyxy':rec['bbox_xyxy'],
                'projected_cuboid_roi_xyxy':rec['roi_xyxy'],'full_mask_bbox_xyxy':rec['full_bbox_xyxy'],'mask':maskname,
                **{k:rec[k] for k in ('occluded','occlusion_fraction','visibility_fraction','visibility_status','occlusion_basis')},'training_ready':False})
        dest = c['original']
        shadow_name = None
        if changed:
            shadow = contact_shadows(target, after, cam, resolved, fr['boxes'], obst)
            if shadow.any():
                shadow_name = name + '_contact_shadow.png'
                Image.fromarray(shadow.astype(np.uint8)*255).save(job/shadow_name)
            dest = name + '_after.png'
            Image.fromarray(after).save(job/dest)
        overlay=dest
        overlay_rows = ([rec for rec in records if rec['camera']==name and 'roi_xyxy' in rec]
                        if fixed_preview else [rec for rec,mask in resolved])
        if overlay_rows:
            overlay=name+'_cuboids.png'
            Image.fromarray(cuboid_overlay(after,overlay_rows,cam,include_failed=fixed_preview)).save(job/overlay)
        cameras[name]={'original':c['original'],'after':dest,'sha256':sha(job/dest),'changed':changed,'overlay':overlay,'overlay_sha256':sha(job/overlay),'contact_shadow_mask':shadow_name}
    visible_indices={rec['index'] for rec in records if rec['status']!='OUT_OF_VIEW'}
    for index,_ in syn:
        if index not in visible_indices:errors.append(f'P1 #{index}: NO_VISIBLE_TARGET_CAMERA')
    ok=bool(syn and nrendered and nresolved==nvisible and not errors and len(cameras)==len(CAMERAS))
    status='RGB_REVIEW_READY' if ok else ('NO_P1_INSERTION' if not syn else ('PARTIAL_RGB_REVIEW' if nrendered else 'RGB_NOT_RENDERED'))
    report={'status':status,'export_review_allowed':ok,'training_ready':False,'fusion_ready':False,'human_qc':'PENDING','p1_token':req['token'],'points_sha256':req['points_sha256'],'boxes':boxes,'dataset':req['dataset'],'frame_id':req['frame_id'],'synthetic_count':len(syn),'visible_object_camera_pairs':nvisible,'rendered_object_camera_pairs':nrendered,'resolved_object_camera_pairs':nresolved,'fully_occluded_object_camera_pairs':nresolved-nrendered,'cameras':cameras,'records':records,'errors':errors,'inserted_annotations_2d':annot,'limitations':['Exact committed P1 pose and donor; ground correction before P1 fit, never independently move RGB.','Clear daytime objects. Placement shortfalls are reported with rejection counts.','Human-approved and offline-QC source views remain separately identified. Ground and wheel contacts are calibrated estimates.','Camera-ray cuboid depths approximate surfaces. Real foreground cuboids can overestimate occlusion; unannotated nearer LiDAR foreground remains a rejection. Model objects have triangle depth.','Occlusion is per camera; stored in review.json, not a global CVAT 3D occluded flag.','Contact shadows are separate from annotations. Novel viewpoints and weather are outside the clear-day renderer.']}
    write(job/'report.json',report);return report

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--project',type=Path,required=True);p.add_argument('--bank-dir',type=Path,required=True);p.add_argument('--job',type=Path,required=True);p.add_argument('--threads',type=int,default=4);a=p.parse_args()
    try:
        r=render(a.project.resolve(),a.bank_dir.resolve(),a.threads,a.job.resolve());print(r['status'],flush=True)
    except Exception:
        traceback.print_exc();sys.exit(1)
if __name__=='__main__':main()
