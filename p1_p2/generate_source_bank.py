"""Generate a review-only P2 source bank from local nuScenes and local weights."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict, deque
import hashlib
import math
import os
from pathlib import Path
import sys
import time

import numpy as np
from PIL import Image, ImageDraw

import p2_render as render
from p2_classes import DETECTOR_CLASSES, PHOTO_CLASSES

SCHEMA = 'p2-offline-source-qc-v1'


def source_candidates(ds, bank, visibility, longitudinal_only=False, excluded=(), labels=("car",)):
    buckets = defaultdict(list)
    sizes = {}
    for donor in bank:
        box = donor['box']
        if box['label'] not in labels or visibility.get(box.get('ann')) != '4':
            continue
        fid = donor['id'].rsplit('#', 1)[0]
        frame = ds['frames'][fid]
        if not render.daylight(frame) or donor['id'] in render.QUARANTINED_DONORS:
            continue
        radius = math.hypot(box['x'], box['y'])
        aspect = box['yaw'] - math.atan2(box['y'],box['x'])
        if longitudinal_only and abs(math.cos(aspect)) < math.cos(math.radians(35)):
            continue
        if not 5 <= radius <= 42:
            continue
        for name, cam in frame.get('cams', {}).items():
            if (donor['id'],name) in excluded:
                continue
            if longitudinal_only and abs(math.cos(render.m.view(box,cam))) < math.cos(math.radians(38)):
                continue
            path = render.m.image_path(ds, cam)
            if path not in sizes:
                with Image.open(path) as source:
                    sizes[path] = source.size
            view = render.m.project(box, cam, *sizes[path], True)
            if not view:
                continue
            x, y, right, bottom = view['roi']
            if min(right - x, bottom - y) < (38 if box['label']=='car' else 11) or bottom-y < 25:
                continue
            angle = math.degrees(render.m.view(box, cam)) % 360
            # Keep distinct depths, viewpoints and capture scenes in the queue.
            key = (box['label'],frame['group'], int(angle // 45), int(radius // 8))
            buckets[key].append((min(right - x, bottom - y), donor, name, cam, path, view))
    return [deque(sorted(bucket, key=lambda row: -row[0])) for _, bucket in sorted(buckets.items())]


def segment(yolo, sam, rgb, roi, points):
    h, w = rgb.shape[:2]
    x0, y0, x1, y1 = roi
    pad = max(24, round(.42 * max(x1-x0, y1-y0)))
    crop = render.ai.clip_box((x0-pad, y0-pad, x1+pad, y1+pad), w, h)
    x, y, right, bottom = crop
    bgr = np.ascontiguousarray(rgb[y:bottom, x:right, ::-1])
    gray = render.cv2.cvtColor(rgb[y0:y1, x0:x1], render.cv2.COLOR_RGB2GRAY)
    render.require(float(np.median(rgb)) >= 60, 'SOURCE_IMAGE_DARK')
    result = yolo.predict(bgr, device='cpu', imgsz=640, conf=.25, verbose=False, save=False)[0]
    boxes = result.boxes.cpu().numpy()
    detections = [
        {'class': result.names[int(c)], 'confidence': float(score),
         'box': render.ai.clip_box(coords + [x, y, x, y], w, h)}
        for coords, c, score in zip(boxes.xyxy, boxes.cls, boxes.conf)
    ]
    det, outcome = render.ai.choose_detection(detections, roi, points, 'car')
    render.require(det is not None, outcome)
    render.require(det['confidence'] >= .6 and det['roi_iou'] >= .65 and
                   det['lidar_coverage'] >= .7, 'SOURCE_YOLO_IDENTITY_UNCERTAIN')
    local_box = render.ai.box_local(det['box'], crop)
    result = sam.predict(bgr, bboxes=[local_box], device='cpu', imgsz=1024,
                         conf=.01, verbose=False, save=False)[0]
    render.require(result.masks is not None and len(result.masks.data) == 1,
                   'SOURCE_SAM_MASK_COUNT')
    cut = result.masks.data[0].cpu().numpy() > .5
    render.require(cut.shape == bgr.shape[:2], 'SOURCE_SAM_MASK_DIMENSIONS')
    mask = np.zeros((h, w), bool)
    mask[y:bottom, x:right] = cut
    qc = render.ai.mask_metrics(mask, None, roi, points)
    render.require(qc['foreground_pixels'] >= 600 and qc['fraction_outside_projected_roi'] <= .025 and
                   qc['lidar_candidate_coverage'] >= .85, 'SOURCE_LIDAR_OR_MASK_ALIGNMENT')
    qc.update(render.source_shape_qc(mask, roi))
    qc.update(render.detection_shape_qc(mask, det['box']))
    mask_box = qc['mask_bbox_xyxy']
    render.require(render.ai.iou(mask_box, det['box']) >= .87, 'SOURCE_SAM_YOLO_EXTENT_DISAGREEMENT')
    render.require(qc['source_mask_largest_component'] >= .995, 'SOURCE_MASK_FRAGMENT')
    # Compare actual object pixels and avoid sharp background bias.
    interior = render.cv2.erode(mask[y0:y1, x0:x1].astype('uint8'), np.ones((3,3), np.uint8)) > 0
    blur = float(render.cv2.Laplacian(gray, render.cv2.CV_64F)[interior].var()) if interior.any() else 0.
    render.require(blur >= 35, 'SOURCE_BLUR_OR_LOW_DETAIL')
    return mask, {**qc, 'yolo': det, 'interior_laplacian_variance': blur}


def segment_labeled(yolo, sam, rgb, roi, points, label, annotation_only=False):
    if label == 'car':
        mask, qc = segment(yolo,sam,rgb,roi,points)
        return mask,qc,'YOLO26N_SAM2_1_T'
    h,w = rgb.shape[:2]
    x0,y0,x1,y1 = roi
    pad = max(20,round(.35*max(x1-x0,y1-y0)))
    crop = render.ai.clip_box((x0-pad,y0-pad,x1+pad,y1+pad),w,h)
    x,y,right,bottom = crop
    image = np.ascontiguousarray(rgb[y:bottom,x:right,::-1])
    render.require(float(np.median(rgb)) >= 60,'SOURCE_IMAGE_DARK')
    prompt, det = roi,None
    if label in DETECTOR_CLASSES and not annotation_only:
        detection = yolo.predict(image,device='cpu',imgsz=512,conf=.25,verbose=False,save=False)[0]
        boxes = detection.boxes.cpu().numpy()
        data = [{'class':detection.names[int(c)],'confidence':float(conf),
                 'box':render.ai.clip_box(coords+[x,y,x,y],w,h)}
                for coords,c,conf in zip(boxes.xyxy,boxes.cls,boxes.conf)]
        det,outcome = render.ai.choose_detection(data,roi,points,label)
        render.require(det is not None,outcome)
        render.require(det['confidence'] >= .55 and det['roi_iou'] >= .43 and det['lidar_coverage'] >= .7,
                       'SOURCE_YOLO_IDENTITY_UNCERTAIN')
        prompt = det['box']
    pts = render.ai.select_spread(points,8)
    prediction = sam.predict(image,bboxes=[render.ai.box_local(prompt,crop)],
                             points=[(pts-[x,y]).tolist()],labels=[[1]*len(pts)],
                             device='cpu',imgsz=1024,conf=.01,verbose=False,save=False)[0]
    render.require(prediction.masks is not None and len(prediction.masks.data)==1,'SOURCE_SAM_MASK_COUNT')
    cut = prediction.masks.data[0].cpu().numpy() > .5
    render.require(cut.shape == image.shape[:2],'SOURCE_SAM_MASK_DIMENSIONS')
    mask = np.zeros((h,w),bool)
    mask[y:bottom,x:right] = cut
    qc = render.ai.mask_metrics(mask,None,roi,points)
    render.require(qc['foreground_pixels'] >= 70 and qc['fraction_outside_projected_roi'] <= .06
                   and qc['lidar_candidate_coverage'] >= .85,'SOURCE_LIDAR_OR_MASK_ALIGNMENT')
    qc.update(render.source_shape_qc(mask,roi,label))
    gray = render.cv2.cvtColor(rgb[y0:y1,x0:x1],render.cv2.COLOR_RGB2GRAY)
    interior = render.cv2.erode(mask[y0:y1,x0:x1].astype('uint8'),np.ones((3,3),np.uint8))>0
    blur = float(render.cv2.Laplacian(gray,render.cv2.CV_64F)[interior].var()) if interior.any() else 0.
    render.require(blur >= 22,'SOURCE_BLUR_OR_LOW_DETAIL')
    if det:
        render.require(render.ai.iou(qc['mask_bbox_xyxy'],det['box']) >= .72,'SOURCE_SAM_YOLO_EXTENT_DISAGREEMENT')
    return mask,{**qc,'yolo':det,'interior_laplacian_variance':blur},'CLASS_LIDAR_SAM2_1_T'


def draw_contact_sheets(out, cards):
    for start in range(0, len(cards), 12):
        subset = cards[start:start+12]
        sheet = Image.new('RGB', (1160, 240 * ((len(subset)+1)//2)), '#e8ecef')
        draw = ImageDraw.Draw(sheet)
        for j, (name, photo, cutout) in enumerate(subset):
            x, y = (j % 2)*580, (j//2)*240
            draw.text((x+8, y+8), name, fill='#121a24')
            for col, im in enumerate((photo, cutout)):
                im.thumbnail((280, 208))
                sheet.paste(im, (x+5+col*290+(280-im.width)//2, y+25+(208-im.height)//2))
        sheet.save(out/f'source_review_{start//12+1:02d}.jpg', quality=94)


def run(args):
    project = args.project.resolve()
    sys.path.insert(0, str(project))
    import core
    import insert

    model_dir = args.models.resolve()
    weights = [model_dir/'yolo26n.pt', model_dir/'sam2.1_t.pt']
    for path in weights:
        render.require(path.is_file(), 'Missing local model: ' + str(path))
    os.environ.setdefault('YOLO_CONFIG_DIR', str(model_dir/'ultralytics_config'))
    os.environ['YOLO_OFFLINE'] = 'true'
    from ultralytics import YOLO, SAM
    import torch

    torch.set_num_threads(args.threads)
    render.cv2.setNumThreads(min(4, args.threads))
    ds = core.load_ds(project/'data'/args.ds)
    ann = render.read(args.dataset/args.version/'sample_annotation.json')
    visibility = {row['token']: row['visibility_token'] for row in ann}
    bank = insert.build_bank(ds, every=1)
    excluded = set()
    if args.exclude_inventory:
        excluded = {(row['donor_id'],row['camera'])
                    for row in render.read(args.exclude_inventory)['views']}
    queues = source_candidates(ds, bank, visibility, args.longitudinal_only, excluded, args.labels)
    approved = render.SavedMasks(project, args.approved_bank, args.threads)
    accepted_instances = Counter()
    failures = Counter()
    by_label, class_attempts = Counter(),Counter()
    done = []
    cards = []
    attempts = 0
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    inventory = out/'generation.json'
    prior = render.read(inventory) if args.resume and inventory.is_file() else {}
    prior_attempts = prior.get('attempts', 0)
    prior_views = {(row['donor_id'], row['camera']): row for row in prior.get('views', [])}
    prior_elapsed = prior.get('elapsed_s', 0)
    failures.update(prior.get('rejections', {}))
    start = time.perf_counter()
    yolo, sam = YOLO(str(weights[0])), SAM(str(weights[1]))
    model_hashes = {file.name: render.sha(file) for file in weights}
    while queues and len(done) < args.limit and attempts < args.max_attempts:
        live = []
        for queue in queues:
            if len(done) >= args.limit or attempts >= args.max_attempts:
                break
            _, donor, name, cam, path, view = queue.popleft()
            if queue:
                live.append(queue)
            box = donor['box']
            did = donor['id']
            instance = (box.get('inst', did), name)
            if accepted_instances[instance] or (did, name) in approved.bank:
                continue
            label = box['label']
            if by_label[label] >= args.per_class or class_attempts[label] >= args.attempts_per_class:
                continue
            class_attempts[label] += 1
            attempts += 1
            if attempts <= prior_attempts:
                if (did, name) in prior_views:
                    done.append(prior_views[did, name])
                    accepted_instances[instance] += 1
                    by_label[label] += 1
                continue
            try:
                frame = ds['frames'][did.rsplit('#', 1)[0]]
                rgb = render.rgb(path)
                h, w = rgb.shape[:2]
                roi = view['roi']
                occlusion = render.source_occlusion_qc(box, cam, roi, frame['boxes'], w, h)
                render.require(occlusion['source_occlusion_proxy_fraction'] <= .04,
                               'SOURCE_OCCLUDED_CUBOID_ESTIMATE')
                points, _ = render.ai.lidar_candidates(core, ds, frame, box, cam, roi, w, h)
                render.require(len(points) >= (6 if label=='car' else 4), 'SOURCE_INSUFFICIENT_VISIBLE_LIDAR')
                if args.scene_group and frame.get('group') == args.scene_group:
                    continue
                mask, qc, method = segment_labeled(yolo, sam, rgb, roi, points, label, args.annotation_only)
                key = hashlib.sha256((did+'|'+name).encode()).hexdigest()[:20]
                folder = out/f'donor_{key}'
                (folder/'recommended').mkdir(parents=True, exist_ok=True)
                mask_path = folder/'recommended'/'mask_full.png'
                Image.fromarray(mask.astype(np.uint8)*255).save(mask_path)
                record = {
                    'schema': SCHEMA, 'qc_status': 'OFFLINE_QC_REVIEW_ONLY', 'training_ready': False,
                    'recommended_method': method, 'donor_id': did, 'camera': name,
                    'source_box': box, 'class': label, 'scene': frame['group'], 'image_path': str(path),
                    'source_image_sha256': render.sha(path), 'mask_file_sha256': render.sha(mask_path),
                    'camera_calibration': {k: cam[k] for k in ('K', 'R', 't')}, 'roi_xyxy': roi,
                    'nuscenes_visibility_token': '4', 'model_sha256': model_hashes, 'qc': {**qc, **occlusion},
                }
                render.write(folder/'report.json', record)
                done.append(record)
                by_label[label] += 1
                accepted_instances[instance] += 1
                x, y, right, bottom = roi
                crop = (max(0,x-12), max(0,y-12), min(w,right+12), min(h,bottom+12))
                src = Image.fromarray(rgb).crop(crop)
                cutout = Image.new('RGB', src.size, '#b9b9b9')
                cutout.paste(src, mask=Image.fromarray(mask.astype(np.uint8)*255).crop(crop))
                cards.append((f'{len(done):02d} {label} {frame["group"]} {name} {did[:8]}#{did.split("#")[1]}', src, cutout))
                print(f'Accepted {len(done)}/{args.limit}, attempt {attempts}: {did} {name}', flush=True)
            except ValueError as exc:
                failures[str(exc)] += 1
        queues = live
    if cards:
        sheet_root = out/f'review_batch_{prior_attempts:04d}'
        sheet_root.mkdir(exist_ok=True)
        draw_contact_sheets(sheet_root, cards)
    summary = {'schema': SCHEMA, 'attempts': attempts, 'accepted': len(done),
               'rejections': dict(failures), 'by_class':dict(by_label), 'class_attempts':dict(class_attempts), 'elapsed_s': round(prior_elapsed+time.perf_counter()-start, 2),
               'views': [{'donor_id': rec['donor_id'], 'camera': rec['camera'], 'scene': rec['scene']}
                         for rec in done]}
    render.write(out/'generation.json', summary)
    print({k:v for k,v in summary.items() if k != 'views'}, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('project', 'dataset', 'models', 'approved-bank', 'out'):
        parser.add_argument('--'+option, type=Path, required=True)
    parser.add_argument('--ds', default='nusc.json', help='dataset JSON in <project>/data (must have camera images)')
    parser.add_argument('--version', default='v1.0-mini', help='nuScenes table folder in --dataset, e.g. v1.0-trainval')
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--longitudinal-only', action='store_true',
                        help='Prioritize forward and rear views for lane-aligned cars')
    parser.add_argument('--exclude-inventory', type=Path)
    parser.add_argument('--labels',nargs='+',choices=sorted(PHOTO_CLASSES),default=['car'])
    parser.add_argument('--per-class',type=int,default=1000000)
    parser.add_argument('--attempts-per-class',type=int,default=1000000)
    parser.add_argument('--annotation-only',action='store_true',
                        help='Use the calibrated annotation and LiDAR as the segmentation prompt')
    parser.add_argument('--scene-group',help='Exclude donor frames in this target scene')
    parser.add_argument('--threads', type=int, default=4)
    parser.add_argument('--limit', type=int, default=48)
    parser.add_argument('--max-attempts', type=int, default=200)
    run(parser.parse_args())


if __name__ == '__main__':
    main()
