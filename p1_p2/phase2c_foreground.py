"""Targeted test of a synthetic truck behind an annotated nuScenes object."""
import argparse
from collections import defaultdict
from pathlib import Path
import sys

import cv2
import numpy as np

import p2_render as p2
from phase2a_diagnostic import Scene, read, write
from phase2c_asset import Candidate, OUTPUT
from phase2c_benchmark import asset_path, revalidate, save_camera_review
from phase2c_material import camera_appearance
from phase2b_validate import run_case


def real_fraction(cam, occluder, box, image_size):
    w,h = image_size
    front = p2.projection(occluder,cam,w,h)
    back = p2.projection(box,cam,w,h)
    if front is None or back is None or not p2.m.intersect(front["roi"],back["roi"]):
        return 0.
    x,y,a,b = back["roi"]
    if (a-x)*(b-y) < 9500:
        return 0.
    u,v = np.meshgrid(np.linspace(x,a,14),np.linspace(y,b,14))
    origin,dirs = p2.rays(cam,np.c_[u.ravel(),v.ravel()])
    rear = p2.box_ray_depth(origin,dirs,box)
    preceding = p2.box_ray_depth(origin,dirs,occluder)
    hits = np.isfinite(rear)
    return float(np.sum(hits & (preceding+p2.DEPTH_MARGIN < rear))/max(1,int(hits.sum())))


def proposals(scene, asset):
    candidates = {}
    dims = dict(zip(("length","width","height"),asset.size))
    cameras = {}
    from PIL import Image
    for name, cam in scene.frame["cams"].items():
        with Image.open(cam["path"]) as im:
            cameras[name] = im.size
    for other in scene.frame["boxes"]:
        if other["label"] not in ("car","truck","bus") or not 5 < scene.core.rng_m(other) < 22:
            continue
        o = np.array([other["x"],other["y"]])
        along = o/np.linalg.norm(o)
        perpendicular = np.array([-along[1],along[0]])
        for distance in (6.,8.,10.,13.):
            for side in (-3.,-2.,-1.,1.,2.,3.):
                center = o+along*distance+perpendicular*side
                x,y = np.round(center,2)
                for yaw in scene.lanes.headings(x,y):
                    key = (float(x),float(y),round(yaw,6))
                    if key in candidates:
                        continue
                    position = dict(label="truck",x=x,y=y,yaw=yaw,z=scene.g.z(x,y)+asset.size[2]/2,**dims)
                    if not scene.g.on_road(position) or scene.collisions(position):
                        continue
                    for name,cam in scene.frame["cams"].items():
                        fraction = real_fraction(cam,other,position,cameras[name])
                        if .09 < fraction < .82:
                            candidates[key] = dict(box=position,predicted_fraction=fraction,camera=name,
                                                   foreground_annotation=other.get("ann"), foreground_class=other["label"])
                            break
    return sorted(candidates.values(), key=lambda row: abs(row["predicted_fraction"]-.28))[:36]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path,required=True)
    parser.add_argument("--candidates", type=Path,required=True)
    parser.add_argument("--name",required=True)
    parser.add_argument("--refine",action="store_true")
    args = parser.parse_args()
    sys.path.insert(0,str(args.project))
    import core
    import insert
    import maps

    cv2.setNumThreads(2)
    asset=Candidate(asset_path(args.candidates,args.name))
    if asset.rejected:
        raise ValueError(asset.rejected)
    ds=core.load_ds(args.project/"data"/"nusc.json")
    groups=defaultdict(list)
    for token,fr in ds["frames"].items():
        if p2.daylight(fr) and len(fr["cams"])==6:
            car_count=sum(b["label"] in ("car","truck","bus") and 5<core.rng_m(b)<22 for b in fr["boxes"])
            groups[fr["group"]].append((car_count,token))
    trials=[(count,tok,scene) for scene,rows in groups.items() for count,tok in sorted(rows,reverse=True)[:2]]
    history=[]
    rendered=0
    out=OUTPUT/"real_foreground_search.json"
    if args.refine:
        history=read(out)
        trials=[(r["screened"],r["frame_id"],r["scene"]) for r in history if r["screened"]]
    for _,fid,label in sorted(trials,reverse=True)[:(4 if args.refine else 12)]:
        landscape=Scene(core,insert,maps,ds,fid)
        proposals_in_frame=proposals(landscape,asset)
        if args.refine:
            expanded = {}
            for item in proposals_in_frame:
                box = item["box"]
                yaw = box["yaw"]
                direction = np.array([np.cos(yaw),np.sin(yaw)])
                normal = np.array([-direction[1],direction[0]])
                for delta in (-1.5,-.75,.75,1.5):
                    for side in (-.45,0.,.45):
                        x,y = [box["x"],box["y"]]+direction*delta+normal*side
                        plausible = landscape.lanes.closest(x,y,yaw)
                        if plausible is not None:
                            expanded[round(x,2),round(y,2),round(plausible,5)] = dict(
                                item, box=dict(box,x=x,y=y,yaw=plausible))
            proposals_in_frame = list(expanded.values())
        seed={"physical_grid":{"valid_poses":[p["box"] for p in proposals_in_frame]}}
        verified, rejects=revalidate(landscape,seed,asset)
        record=dict(scene=label,frame_id=fid,screened=len(proposals_in_frame),pass_count=len(verified),
                    rejections=rejects, local_refinement=args.refine)
        history.append(record)
        write(out,history)
        print(label,fid,"targeted",len(proposals_in_frame),"passed",len(verified),flush=True)
        if not verified:
            continue
        for pose in verified:
            target=proposals_in_frame[pose["index"]]
            cam = landscape.frame["cams"][target["camera"]]
            from PIL import Image
            with Image.open(cam["path"]) as img:
                sizes = img.size
            foreground = next((b for b in landscape.frame["boxes"] if b.get("ann")==target["foreground_annotation"]),None)
            if foreground is None or not .06 < real_fraction(cam,foreground,pose["box"],sizes) < .88:
                continue
            folder=OUTPUT/asset.name/f"{label}_{fid[:8]}_real_foreground"
            try:
                result=run_case(landscape,asset,[pose],folder,camera_appearance)
            except ValueError as exc:
                record["render_failure"]=str(exc)
                write(out,history)
                break
            save_camera_review(folder,result)
            record["case"]=folder.relative_to(OUTPUT).as_posix()
            record["tested_target"]=target
            actual=result["cameras"][target["camera"]]["records"][0]
            record["observed"]=actual
            write(out,history)
            rendered+=1
            if actual["status"] in ("PARTIALLY_OCCLUDED","FULLY_OCCLUDED") and actual["real_occluded_pixels"]>0:
                return
            break
        if rendered>=2:
            return


if __name__=="__main__":
    main()
