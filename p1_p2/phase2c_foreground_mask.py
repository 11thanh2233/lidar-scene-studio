"""Validate one cached real-vehicle outline against the Phase 2C depth proxy."""
import argparse
from pathlib import Path
import sys

import cv2
import numpy as np
from PIL import Image

import p2_render as p2
from phase2a_diagnostic import Scene, read, write
from phase2b_validate import run_case
from phase2c_asset import Candidate, OUTPUT
from phase2c_benchmark import asset_path, save_camera_review
from phase2c_material import camera_appearance


def constrain_clip(real_ann, real_mask):
    def clip(target, cam, box, projection, others, obstacles, rendered, depth):
        real_box = next(b for b in others if b.get("ann")==real_ann)
        yy, xx = np.where(real_mask & rendered)
        origin, directions = p2.rays(cam,np.c_[xx,yy])
        hide = p2.box_ray_depth(origin,directions,real_box)+p2.DEPTH_MARGIN < depth[yy,xx]
        constrained = rendered.copy()
        constrained[yy[hide],xx[hide]] = False
        others = [b for b in others if b.get("ann")!=real_ann]
        final, q = p2.clip_foreground(target,cam,box,projection,others,obstacles,constrained,depth)
        count = int(hide.sum())
        q["full_mask_pixels"] += count
        q["full_bbox_xyxy"] = p2.m.mask_box(rendered)
        q["real_occluded_pixels"] += count
        if count:
            q["real_occluders"].append(dict(label=real_box["label"],ann=real_ann,pixels=count,
                                            basis="CACHED_REAL_IMAGE_MASK_AND_CUBOID_RAY_DEPTH"))
        return final,q
    return clip


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project",type=Path,required=True)
    parser.add_argument("--candidates",type=Path,required=True)
    args=parser.parse_args()
    sys.path.insert(0,str(args.project))
    import core
    import insert
    import maps

    cv2.setNumThreads(2)
    path=OUTPUT/"real_foreground_search.json"
    history=read(path)
    base=next(r for r in history if r.get("case") and not r.get("outline_refined"))
    directory=OUTPUT/base["case"]
    target=base["tested_target"]
    camera=target["camera"]
    provenance=read(directory/camera/"foreground_sam_audit.json")
    assert provenance["annot"]==target["foreground_annotation"]
    ds=core.load_ds(args.project/"data"/"nusc.json")
    scene=Scene(core,insert,maps,ds,base["frame_id"])
    assert p2.sha(Path(scene.frame["cams"][camera]["path"]))==provenance["source_sha"]
    with Image.open(directory/camera/"foreground_sam_candidate.png") as image:
        proposed=np.array(image)>0
    _, ids, stats, _ = cv2.connectedComponentsWithStats(proposed.astype(np.uint8),8)
    mask=ids==int(1+stats[1:,cv2.CC_STAT_AREA].argmax())
    assert mask.sum()>.9*proposed.sum()
    candidate=Candidate(asset_path(args.candidates,directory.parent.name))
    baseline=read(directory/"result.json")
    poses=[dict(p,transform=np.asarray(p["transform"])) for p in baseline["geometry"]]
    destination=directory.with_name(directory.name+"_mask_checked")

    def appearance(s,a,ps,cam,image):
        value=camera_appearance(s,a,ps,cam,image)
        if cam is s.frame["cams"][camera]:
            value.clip_foreground=constrain_clip(provenance["annot"],mask)
        return value

    test=run_case(scene,candidate,poses,destination,appearance)
    save_camera_review(destination,test)
    Image.fromarray((mask*255).astype(np.uint8)).save(destination/camera/"validated_foreground_outline.png")
    outcome=test["cameras"][camera]["records"][0]
    history.append(dict(base,case=destination.relative_to(OUTPUT).as_posix(),observed=outcome,
                        outline_refined=True, mask_pixels=int(mask.sum()), source_case=base["case"]))
    write(path,history)
    print(outcome["status"],"real occluded pixels",outcome.get("real_occluded_pixels"),flush=True)


if __name__=="__main__":
    main()
