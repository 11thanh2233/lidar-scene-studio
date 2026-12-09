"""Conservative real foreground masks fitted to calibrated LiDAR."""
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from scipy.spatial import cKDTree

import p2_render as p2
from phase2a_diagnostic import read


def clip_with_depth(target, cam, box, projection, others, obstacles, rendered, depth,
                    evidence=None):
    """Hide only reviewed image pixels with independently supported depth."""
    visible = rendered.copy()
    occluders = []
    audit = {}
    uncertain = 0
    if evidence is not None:
        sam, outline, estimated = evidence
        agreed = sam & outline
        xy,z = p2.m.projected_points(obstacles,cam,target.shape[1],target.shape[0])
        inner = cv2.erode(agreed.astype(np.uint8),np.ones((7,7),np.uint8))>0
        support = inner[xy[:,1],xy[:,0]] & np.isfinite(estimated[xy[:,1],xy[:,0]])
        points, measured = xy[support],z[support]
        if len(points)>=20:
            predicted = estimated[points[:,1],points[:,0]]
            fit = np.arange(len(points))%3!=0
            bias = float(np.median(measured[fit]-predicted[fit]))
            error = float(np.quantile(np.abs(measured[~fit]-predicted[~fit]-bias),.95))
            upper = estimated+bias+max(.25,error)
            y,x = np.where(agreed & rendered)
            distance,index = cKDTree(points).query(np.c_[x,y])
            nearer = (distance<=24)&(upper[y,x]+p2.DEPTH_MARGIN<depth[y,x])
            nearer &= measured[index]+max(.25,error)+p2.DEPTH_MARGIN<depth[y,x]
            visible[y[nearer],x[nearer]] = False
            # Keep original RGB around ambiguous measured returns at the reviewed
            # seam. These pixels are withheld, never counted as confirmed occlusion.
            px,py = xy.T
            border = (cv2.distanceTransform((~agreed).astype(np.uint8),cv2.DIST_L2,5)<=5.5)
            seed = visible[py,px] & border[py,px] & ~agreed[py,px] & (z+max(.25,error)<depth[py,px])
            if seed.any():
                nearby, nearest = cKDTree(points).query(xy[seed])
                candidate = xy[seed][(nearby<=24)&(np.abs(measured[nearest]-z[seed])<=max(.25,error))]
                seam = np.zeros(rendered.shape,np.uint8)
                for sx,sy in candidate:
                    cv2.circle(seam,(int(sx),int(sy)),2,1,-1)
                protected = (seam>0)&border&visible
                uncertain = int(protected.sum())
                visible[protected] = False
            audit = dict(sam_outline_iou=float(agreed.sum()/(sam|outline).sum()),
                         lidar_calibration_points=int(fit.sum()), lidar_holdout_points=int((~fit).sum()),
                         model_depth_bias_m=bias, lidar_holdout_p95_absolute_residual_m=error)
            occluders.append(dict(pixels=int(nearer.sum()),basis="AGREED_IMAGE_MASK_AND_LIDAR_CALIBRATED_DEPTH"))
    return visible,dict(full_mask_pixels=int(rendered.sum()),full_bbox_xyxy=p2.m.mask_box(rendered),
                        real_occluded_pixels=int(rendered.sum()-visible.sum())-uncertain,
                        uncertain_foreground_pixels=uncertain,real_occluders=occluders,
                        target_ray_miss_pixels=0,bbox_xyxy=p2.m.mask_box(visible),mask_pixels=int(visible.sum()),
                        foreground_depth_audit=audit)


def load_evidence(root, frame_id, camera, source):
    folder = root/frame_id/camera
    manifest = folder/"evidence.json"
    if not manifest.is_file():
        return None
    if read(manifest)["source_sha"]!=p2.sha(Path(source)):
        return None
    with Image.open(folder/"sam.png") as image:
        sam = np.asarray(image)>0
    with Image.open(folder/"outline.png") as image:
        outline = np.asarray(image)>0
    estimated = np.load(folder/"depth.npy",allow_pickle=False)
    return sam,outline,estimated
