"""Build a bounded, reusable nuScenes asset cache from existing data and models."""
import argparse
from collections import Counter, defaultdict
from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import sys

import numpy as np
from PIL import Image

from generate_source_bank import segment_labeled
from multiview_assets import ROOT, SCHEMA, LABELS, center, dimensions_match, track_key, yaw_rotation
from p2_ground import GroundContact
import p2_render as r
from strict_masks import OFFLINE_BANK_SCHEMA, file_sha, read_offline_bank


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.pending')
    r.write(temp, value)
    temp.replace(path)


def mask_folder(donor, name):
    key = hashlib.sha256(f'{donor}|{name}'.encode()).hexdigest()[:20]
    return ROOT / f'donor_{key}'


def code(exc):
    return str(exc).split(':', 1)[0]


class Builder:
    def __init__(self, args):
        sys.path.insert(0, str(args.project))
        import app
        self.app, self.core = app, app.core
        self.ds = app.get_ds('nusc.json')
        self.frames = self.ds['frames']
        self.args = args
        metadata = args.dataset / 'v1.0-mini'
        self.anns = {x['token']: x for x in r.read(metadata/'sample_annotation.json')}
        self.samples = {x['token']: x for x in r.read(metadata/'sample.json')}
        self.images = {x['filename']: x for x in r.read(metadata/'sample_data.json')}
        self.instances = {x['token']: x for x in r.read(metadata/'instance.json')}
        self.categories = {x['token']: x['name'] for x in r.read(metadata/'category.json')}
        self.provider = r.SavedMasks(args.project,args.bank,args.threads, include_offline=True)
        self.prior = {}
        for directory in sorted(ROOT.parent.glob('*candidates')):
            self.prior.update(read_offline_bank(directory,r.QUARANTINED_DONORS))
        self.entries = {}
        staged = ROOT/'generation.json'
        entries = r.read(staged) if staged.is_file() else {}
        self.new_masks = {(e['donor_id'],e['camera']) for e in entries.get('views', [])}
        ledger = ROOT/'attempts.json'
        self.attempts = r.read(ledger) if ledger.is_file() else {}
        self.goals = defaultdict(list)
        self.tracks = defaultdict(list)
        self.audit = {}
        self.anchor_ids = set()
        self.sam = None
        self.model_hash = None
        for fid, frame in self.frames.items():
            if frame.get('source','real') != 'real' or not r.daylight(frame):
                continue
            for idx, box in enumerate(frame['boxes']):
                ann = self.anns.get(box.get('ann'))
                key = track_key(frame.get('group'),box)
                if key and ann and ann['sample_token']==fid and ann['instance_token']==box['inst']:
                    self.tracks[key].append((f'{fid}#{idx}',fid,frame,box,ann))

    @lru_cache(maxsize=8)
    def ground(self, fid):
        frame = self.frames[fid]
        cloud = self.core.read_pts(self.ds, frame)
        g = self.core.ground(self.ds,frame,cloud,frame['boxes'],use_map=False)
        return cloud, g, GroundContact(self.core,self.ds,frame,cloud,g)

    @lru_cache(maxsize=700)
    def image_size(self, path):
        with Image.open(path) as image:
            return image.size

    def goal(self, frame_id, box):
        frame = self.frames[frame_id]
        for name, cam in frame['cams'].items():
            path = self.core._abs(self.ds,cam['path'])
            w,h = self.image_size(path)
            pr = r.projection(box,cam,w,h)
            if pr is not None:
                self.goals[box['label']].append((box['donor'],name,box,cam,pr))

    def load_goals(self):
        baseline = r.read(self.args.baseline)
        exact = baseline[0]
        assert exact['lidar']==6 and exact['rgb']==0 and exact['frame_id']=='ca9a282c9e77460f8360f564131a8af5'
        for row in baseline:
            if row['label'] in LABELS:
                for box in row['boxes']:
                    self.goal(row['frame_id'],box)
                    self.anchor_ids.add(box['donor'])
        # A small real-P1 truck sample supplies target viewpoints when strict P2
        # could not commit a placement. Standalone P1 is not modified.
        ds = self.ds
        frames = {fid:fr for fid,fr in ds['frames'].items() if any(b['label']=='truck' for b in fr['boxes'])}
        bank = self.app.insert.build_bank({**ds,'frames':frames},every=1)
        freq = Counter(d['box']['label'] for d in bank)
        for row in baseline:
            if row['label']!='truck' or row['k']!=3:
                continue
            fid = row['frame_id']
            _, boxes, _ = self.app.insert.insert_one(ds,fid,bank,freq,'p1',3,row['seed'],labels=['truck'])
            for box in boxes:
                if box.get('synthetic'):
                    self.goal(fid,box)
                    self.anchor_ids.add(box['donor'])
        return exact

    def observations(self, key):
        for donor,fid,frame,box,ann in self.tracks[key]:
            if donor in r.QUARANTINED_DONORS:
                continue
            for name, cam in frame['cams'].items():
                path = self.core._abs(self.ds,cam['path'])
                w,h = self.image_size(path)
                projection = r.m.project(box,cam,w,h,True)
                pair = donor,name
                old = self.provider.bank.get(pair)
                prior = self.prior.get(pair)
                if projection is None or min(projection['roi'][2]-projection['roi'][0],
                                             projection['roi'][3]-projection['roi'][1])<12:
                    continue
                if ann['visibility_token']!='4' and pair not in self.provider.reviewed:
                    continue
                yield dict(donor_id=donor,frame_id=fid,frame=frame,box=box,ann=ann,name=name,cam=cam,
                           path=path,projection=projection,pair=pair,old=old,prior=prior,w=w,h=h)

    def rank(self, obs):
        box,cam,pr = (obs[k] for k in ('box','cam','projection'))
        hits, fails = [], Counter()
        for donor,name,target,target_cam,target_pr in self.goals[box['label']]:
            if box.get('inst')!=target.get('inst') or not dimensions_match(box,target):
                continue
            try:
                _, metrics=r.geometry(box,cam,pr,target,target_cam,target_pr)
                hits.append([donor,name,round(metrics['view_delta_deg'],2),round(metrics['corner_rmse_px'],2)])
            except ValueError as exc:
                fails[code(exc)]+=1
        obs['hits'], obs['failures'] = hits, dict(fails)
        obs['angle'] = math.degrees(r.m.view(box,cam))%360
        obs['bearing_error'] = min((r.m.angdiff(r.m.view(box,cam),r.m.view(target,target_cam))
                                    for _,_,target,target_cam,tpr in self.goals[box['label']]
                                    if target.get('inst')==box.get('inst') and tpr.get('corners') is not None),
                                   default=180.)
        return (-len(hits), obs['bearing_error'], sum(h[2] for h in hits), obs['donor_id'],obs['name'])

    def adds_view(self, obs):
        key=track_key(obs['frame']['group'],obs['box'])
        distance=math.hypot(obs['box']['x'],obs['box']['y'])
        return not any(track_key(x['scene'],x['box'])==key
                       and r.m.angdiff(math.radians(obs['angle']),math.radians(x['viewing_angle_deg']))<12.
                       and abs(distance-math.hypot(x['box']['x'],x['box']['y']))<.15*distance
                       for x in self.entries.values())

    def source_checks(self, obs):
        box, fid, cam = obs['box'],obs['frame_id'],obs['cam']
        _,_,ground = self.ground(fid)
        plane = ground.surface(box)[0]
        roi=obs['projection']['roi']
        occ=r.source_occlusion_qc(box,cam,roi,obs['frame']['boxes'],obs['w'],obs['h'])
        limit = .12 if obs['pair'] in self.provider.reviewed else .04
        r.require(occ['source_occlusion_proxy_fraction']<=limit,'SOURCE_OCCLUDED_CUBOID_ESTIMATE')
        points,_=r.ai.lidar_candidates(self.core,self.ds,obs['frame'],box,cam,roi,obs['w'],obs['h'])
        r.require(len(points)>=4,'SOURCE_INSUFFICIENT_VISIBLE_POINTS')
        return plane,occ,points

    def generate(self, obs, plane, occ, points):
        if self.sam is None:
            os.environ['YOLO_CONFIG_DIR']=str(self.args.models/'ultralytics_config')
            os.environ['YOLO_OFFLINE']='true'
            from ultralytics import SAM
            import torch
            torch.set_num_threads(self.args.threads)
            model=self.args.models/'sam2.1_t.pt'
            self.sam=SAM(str(model))
            self.model_hash=r.sha(model)
        image=r.rgb(obs['path'])
        mask,qc,method=segment_labeled(None,self.sam,image,obs['projection']['roi'],points,obs['box']['label'],True)
        r.require(qc['fraction_outside_projected_roi']<=.025,'SOURCE_MASK_QC_FAILED')
        r.source_wheel_contacts(obs['box'],obs['cam'],mask,plane)
        folder=mask_folder(*obs['pair'])
        (folder/'recommended').mkdir(parents=True,exist_ok=True)
        mask_path=folder/'recommended'/'mask_full.png'
        Image.fromarray(mask.astype(np.uint8)*255).save(mask_path)
        record=dict(schema=OFFLINE_BANK_SCHEMA,qc_status='OFFLINE_QC_REVIEW_ONLY',training_ready=False,
                    recommended_method=method,donor_id=obs['donor_id'],camera=obs['name'],class_=obs['box']['label'])
        record['class']=record.pop('class_')
        record.update(source_box=obs['box'],image_path=str(obs['path']),source_image_sha256=r.sha(obs['path']),
                      mask_file_sha256=r.sha(mask_path),camera_calibration={k:obs['cam'][k] for k in ('K','R','t')},
                      roi_xyxy=obs['projection']['roi'],nuscenes_visibility_token='4',
                      model_sha256={'sam2.1_t.pt':self.model_hash},qc={**qc,**occ})
        put(folder/'report.json',record)
        return folder,record

    def cache_observation(self, obs, source, plane):
        self.provider.bank[obs['pair']]=source
        donor,name=obs['pair']
        names=self.provider.keys_by_donor.setdefault(donor,[])
        if name not in names:names.append(name)
        views,errors=r.prepare_saved_views(self.provider,self.core,self.ds,obs['frame'],obs['box'],donor)
        view=next((v for v in views if v[0]==name),None)
        r.require(view is not None,'SOURCE_VALIDATION_FAILED: '+' | '.join(errors))
        # Reuse the exact authorized/staged mask bytes. Store a lossless crop
        # with an origin so original calibration stays in full-image pixels.
        key=hashlib.sha256(f'{donor}|{name}'.encode()).hexdigest()[:20]
        cache=ROOT/'observations'/key
        cache.mkdir(parents=True,exist_ok=True)
        box_xy=r.m.mask_box(view[4]); x,y,x2,y2=box_xy
        rgb_path=cache/'rgb.png'; mask_path=cache/'mask.png'
        if not rgb_path.is_file():Image.fromarray(view[2][y:y2,x:x2]).save(rgb_path)
        if not mask_path.is_file():Image.fromarray(view[4][y:y2,x:x2].astype(np.uint8)*255).save(mask_path)
        ds_file=obs['path'].relative_to(self.args.dataset).as_posix()
        sample_data=self.images.get(ds_file,{})
        box=obs['box']; ann=obs['ann']; sample=self.samples[obs['frame_id']]
        entry=dict(donor_id=donor,camera=name,box=box,scene=obs['frame']['group'],
                   scene_token=sample['scene_token'],instance_token=ann['instance_token'],
                   annotation_token=ann['token'],sample_token=obs['frame_id'],sample_data_token=sample_data.get('token'),
                   category=self.categories[self.instances[ann['instance_token']]['category_token']],
                   timestamp=sample_data.get('timestamp'),viewing_angle_deg=math.degrees(r.m.view(box,obs['cam']))%360,
                   calibration={k:obs['cam'][k] for k in ('K','R','t')},image_path=str(obs['path']),
                   image_size=[obs['w'],obs['h']],crop_xyxy=box_xy,rgb_crop=str(rgb_path.relative_to(ROOT)),
                   rgb_crop_sha256=file_sha(rgb_path),mask_crop=str(mask_path.relative_to(ROOT)),
                   mask_crop_sha256=file_sha(mask_path),full_mask=str(source[0]/'recommended'/'mask_full.png'),
                   ground_relative_center=plane.tolist(),ground_contacts=view[-1]['source_wheel_contacts'],
                   source_validation=view[-1],mask_provenance=str(source[0]/'report.json'))
        self.entries[obs['pair']]=entry
        return entry

    def promote(self, obs, source):
        folder=mask_folder(*obs['pair'])
        if folder!=source[0] and not folder.exists():
            shutil.copytree(source[0],folder)
        self.new_masks.add(obs['pair'])

    def save_anchor(self, donor):
        fid,idx=donor.rsplit('#',1)
        frame=self.frames[fid]; box=frame['boxes'][int(idx)]
        pts,g,_=self.ground(fid)
        hits=pts[self.core.in_box(pts,box)]
        gz=float(g.z(box['x'],box['y']))
        if len(hits)<self.app.insert.MIN_PTS or not -.15<=box['z']-box['height']/2-gz<=.3:
            return None
        local=((hits[:,:3]-center(box))@yaw_rotation(box)).astype(np.float32)
        file=ROOT/'geometry'/f'{fid}_{idx}.npz'; file.parent.mkdir(parents=True,exist_ok=True)
        with file.open('wb') as output:
            np.savez_compressed(output,sensor_points=hits,local_points=local)
        lidar=self.core._abs(self.ds,frame['bin'])
        stat=lidar.stat()
        return dict(scene=frame['group'],box=box,geometry=str(file.relative_to(ROOT)),geometry_sha256=file_sha(file),
                    lidar_path=str(lidar),lidar_stamp=[stat.st_size,stat.st_mtime_ns],ground_z=gz,
                    measured_points=len(local),instance_token=box['inst'],annotation_token=box['ann'])

    def run(self):
        ROOT.mkdir(parents=True,exist_ok=True)
        exact=self.load_goals()
        target_tracks={track_key(self.frames[d.rsplit('#',1)[0]].get('group'),
                                self.frames[d.rsplit('#',1)[0]]['boxes'][int(d.rsplit('#',1)[1])])
                       for d in self.anchor_ids}
        active_tracks={track_key(self.frames[rid.rsplit('#',1)[0]].get('group'),rec['source_box'])
                       for (rid,_),(_,rec) in self.provider.bank.items() if rid.rsplit('#',1)[0] in self.frames}
        rows=[obs for key in sorted((target_tracks|active_tracks)-{None}) for obs in self.observations(key)]
        rows.sort(key=self.rank)
        # Validate active assets first, then reuse staged observations that
        # offer a distinct angle/range in one of the relevant physical tracks.
        for obs in sorted(rows,key=lambda o: not bool(o['old'])):
            pair=obs['pair']
            source=obs['old'] or (obs['prior'] if obs['hits'] or self.adds_view(obs) else None)
            if source is None: continue
            try:
                plane,_,_=self.source_checks(obs)
                self.cache_observation(obs,source,plane)
                if not obs['old']:self.promote(obs,source)
            except (ValueError,OSError) as exc:
                self.audit['|'.join(pair)]=str(exc)
        covered={tuple(h[:2]) for obs in rows if obs['pair'] in self.entries for h in obs['hits']}
        generated=0
        for obs in rows:
            pair=obs['pair']; key='|'.join(pair)
            if generated>=self.args.max_new:break
            if obs['old'] or obs['prior'] or key in self.attempts:
                continue
            uncovered=any(tuple(h[:2]) not in covered for h in obs['hits'])
            # Same measured bearing can serve another depth on the same
            # scene's placement grid. Do not retry known masks or blind angles.
            useful_angle=obs['bearing_error']<=10. and self.adds_view(obs)
            if not uncovered and not useful_angle:
                continue
            try:
                plane,occ,points=self.source_checks(obs)
            except (ValueError,OSError) as exc:
                self.audit[key]=str(exc)
                continue
            generated+=1
            try:
                source=self.generate(obs,plane,occ,points)
                self.cache_observation(obs,source,plane)
                self.promote(obs,source)
                covered.update(tuple(h[:2]) for h in obs['hits'])
                self.attempts[key]='accepted'
            except (ValueError,OSError) as exc:
                self.attempts[key]=str(exc)
            put(ROOT/'attempts.json',self.attempts)
            print('segmentation',key,self.attempts[key],flush=True)
        anchor_ids=self.anchor_ids | {d for d,_ in self.entries}
        anchors={}
        for did in sorted(anchor_ids):
            row=self.save_anchor(did)
            if row:anchors[did]=row
        put(ROOT/'generation.json',dict(schema=OFFLINE_BANK_SCHEMA,views=[dict(donor_id=d,camera=c) for d,c in sorted(self.new_masks)]))
        put(ROOT/'asset_index.json',dict(schema=SCHEMA,anchors=anchors,observations=list(self.entries.values())))
        exact_ids={b['donor'] for b in exact['boxes']}
        wanted={d for d,*_ in self.goals['bus']} & exact_ids
        evidence=[]
        records={(x['donor_id'],x['camera']):x for x in exact['records']}
        for d in sorted(wanted):
            baseline_box=next(b for b in exact['boxes'] if b['donor']==d)
            source_frame=self.frames[d.rsplit('#',1)[0]]
            track=track_key(source_frame.get('group'),baseline_box)
            same=[o for o in rows if track_key(o['frame'].get('group'),o['box'])==track]
            for camera in r.CAMERAS:
                baseline_record=records[d,camera]
                hits=[(o,h) for o in same for h in o['hits'] if h[:2]==[d,camera]]
                target=next((g for g in self.goals['bus'] if g[:2]==(d,camera)),None)
                failures=Counter()
                if target:
                    for o in same:
                        try:r.geometry(o['box'],o['cam'],o['projection'],*target[2:])
                        except ValueError as e:failures[code(e)]+=1
                desired=None
                closest=[]
                if target:
                    desired=round(math.degrees(r.m.view(target[2],target[3]))%360,2)
                    for o in sorted(same,key=lambda x:r.m.angdiff(math.radians(desired),math.radians(x['angle'])))[:3]:
                        row=dict(donor_id=o['donor_id'],camera=o['name'],source_angle_deg=round(o['angle'],2),
                                 view_delta_deg=round(r.m.angdiff(math.radians(desired),math.radians(o['angle'])),2),
                                 cached=o['pair'] in self.entries)
                        if target[4].get('corners') is not None:
                            src=o['projection']['corners'];dst=target[4]['corners']
                            affine,_,sv=r.m.affine(src,dst)
                            residual=np.c_[src,np.ones(len(src))]@affine.T-dst
                            row['affine_corner_rmse_px']=round(float(np.sqrt(np.mean(np.square(residual).sum(axis=1)))),2)
                            row['affine_scales']=np.asarray(sv).round(3).tolist()
                        closest.append(row)
                evidence.append(dict(donor_id=d,instance_token=baseline_box['inst'],camera=camera,
                    status=baseline_record['status'],reason=baseline_record.get('reason'),
                    target_angle_deg=desired,nearest_measured_views=closest,
                    observed_camera_views=len(same),geometry_rejections=dict(failures),
                    geometry_compatible=[dict(donor_id=o['donor_id'],camera=o['name'],saved=o['pair'] in self.entries,
                                              angle_deg=h[2],corner_rmse_px=h[3]) for o,h in hits]))
        summary=dict(valid_observations=dict(Counter(e['box']['label'] for e in self.entries.values())),
                     new_masks=len(self.new_masks),segmentation_calls=generated,anchors=len(anchors),
                     per_camera_baseline=evidence,source_rejections=self.audit,segmentation_ledger=self.attempts)
        put(self.args.baseline.parent/'source_audit.json',summary)
        print({k:summary[k] for k in ('valid_observations','new_masks','segmentation_calls','anchors')},flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('project','dataset','bank','models','baseline'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--threads',type=int,default=4)
    parser.add_argument('--max-new',type=int,default=12)
    args=parser.parse_args()
    r.cv2.setNumThreads(args.threads)
    Builder(args).run()


if __name__=='__main__':
    main()
