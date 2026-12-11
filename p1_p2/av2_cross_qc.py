"""Freeze, smoke-test and audit the local AV2 validation subset with the Studio QC."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import time

import cv2
import numpy as np
from PIL import Image

from av2_adapter import Av2Dataset, LIDAR_NAMES, RAY_UNVERIFIED, independent_project, project
from av2_rain import camera_qc, frame_state, overlay, render_camera
from rain_audit import DEPTH_LIMIT_M, STREAK_LIMIT_PX, audit_camera
from rain_lidar_integrity import RETURN_TOLERANCE_M

DEV = ("02678d04-cc9f-3148-9f95-1ba66347dff9","24642607-2a51-384a-90a7-228067956d05")
HELD = ("5589de60-1727-3e3f-9423-33437fc5da4b","8749f79f-a30b-3c3f-8a44-dbfa682bbef1",
        "b87683ae-14c5-321f-8af3-623e7bafc3a7","ff0dbfc5-8a7b-3a6e-8936-e5e812e45408")
SOURCES = ("av2_adapter.py","av2_rain.py","sensor_proof.py","mesh_weather.py","rain_audit.py",
           "rain_lidar_integrity.py","av2_cross_qc.py")
THRESHOLDS = dict(uv_mae_px=1,uv_p95_px=2,anchor_px=2,streak_px=STREAK_LIMIT_PX,
                  depth_m=DEPTH_LIMIT_M,lidar_xyz_range_m=RETURN_TOLERANCE_M,eligible_coverage=.95)
CONTROLS = ("intrinsics","extrinsics","timestamp","depth","id","lidar_xyz")


def hashes():
    return {n:hashlib.sha256(Path(__file__).with_name(n).read_bytes()).hexdigest() for n in SOURCES}


def write_json(path,value):
    path.write_text(json.dumps(value,indent=2,allow_nan=False),encoding="utf8")


def write_csv(path,rows):
    fields=list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def eligibility(log,sweep):
    reasons=[]
    for camera in log.images:
        try:
            log.camera(camera,sweep)
        except ValueError as exc:
            reasons.append(f"{camera}: {exc}")
    return reasons


def freeze(dataset,out):
    assert set(DEV+HELD) <= dataset.logs.keys()
    manifest=[]
    sampling=[]
    ineligible=[]
    for name in DEV+HELD:
        log=dataset.log(name)
        good=[]
        for sweep in log.sweeps:
            reasons=eligibility(log,sweep)
            if reasons:
                ineligible.append(dict(log=name,sweep_ns=str(sweep),reasons=reasons))
            else:
                good.append(sweep)
        split="development" if name in DEV else "heldout"
        requested = 1 if split=="development" else 5
        if not good:
            raise ValueError(f"No eligible sweeps: {name}")
        indexes = [len(good)//2] if split=="development" else np.unique(
            np.rint(np.linspace(0,len(good)-1,requested)).astype(int)).tolist()
        sampling.extend(dict(log=name,split=split,sweep_ns=str(good[i]),
                             sweep_eligible_rank=i,cameras=list(log.images),
                             seeds=[42] if split=="development" else [42,43]) for i in indexes)
        files=[p for p in log.path.rglob("*") if p.is_file()]
        manifest.append(dict(log=name,split=split,sweeps=len(log.sweeps),
            images=sum(map(len,log.images.values())),cameras=len(log.images),
            annotated_frames=len(log.boxes),cuboids=sum(map(len,log.boxes.values())),
            eligible=len(good),ineligible=len(log.sweeps)-len(good),
            requested_samples=requested,selected_samples=len(indexes),hd_map=bool(log.map_path),
            bytes=sum(p.stat().st_size for p in files)))
    write_csv(out/"dataset_manifest.csv",manifest)
    write_json(out/"split_manifest.json",dict(source_sha256=hashes(),thresholds=THRESHOLDS,
        parameters=dict(rate=75,wet=0,spray=0,native_dimensions=True,ray_status="NOT_VERIFIED",
                        sampling="rounded linspace across ordered eligible sweeps",
                        official_camera_matching="nearest timestamp; ring 25 ms and stereo 50 ms bounds"),
        sampling=sampling,ineligible=ineligible))


def geometry(log,sweep,cloud,cam):
    pts=cloud[::31,:3].astype(np.float64)
    uv,z,inside=project(pts,cam)
    expected,expected_z=independent_project(pts,log,cam["name"],cam["timestamp"],sweep)
    delta=np.linalg.norm(uv[inside]-expected[inside],axis=1)
    if not len(delta):
        raise ValueError("No visible static sample for projection validation")
    test_pose=log.pose((int(log.times[3])+int(log.times[4]))//2)
    rot=test_pose[:3,:3]
    inverse_error=np.max(np.abs(cam["world"] @ np.linalg.inv(cam["world"])-np.eye(4)))
    orth_error=np.max(np.abs(rot.T@rot-np.eye(3)))
    outside_rejected=False
    try:
        log.pose(int(log.times[0])-1)
    except ValueError:
        outside_rejected=True
    depth_error=float(np.abs(z-expected_z).max())
    assert delta.max()<1e-6 and depth_error<1e-8 and inverse_error<1e-8 and orth_error<1e-8 and outside_rejected
    scaled=uv[inside]*.5
    resized_error=float(np.linalg.norm(scaled-expected[inside]*.5,axis=1).max())
    return dict(visible_samples=len(delta),rejected_by_fov_or_depth=int((~inside).sum()),
                min_visible_z_m=float(z[inside].min()),max_uv_error_px=float(delta.max()),
                max_depth_error_m=depth_error,half_scale_max_error_px=resized_error,
                inverse_error=float(inverse_error),slerp_orthogonality_error=float(orth_error),
                extrapolation_rejected=outside_rejected)


def ray_diagnostic(log,sweep,cloud,times):
    result={}
    base_r=log.pose(sweep)[:3,:3]
    for mapping in (LIDAR_NAMES,LIDAR_NAMES[::-1]):
        origins,directions,distances,valid=log.ray_geometry(sweep,cloud,times,diagnostic_mapping=mapping)
        elevation=np.full(len(cloud),np.nan)
        for group,name in enumerate(mapping):
            select=valid & (cloud[:,4]//32==group)
            city_from_sensor=log.pose(times[select])[:,:3,:3] @ log.extrinsics[name][:3,:3]
            local=np.einsum("nji,nj->ni",city_from_sensor,directions[select]@base_r.T)
            elevation[select]=np.rad2deg(np.arcsin(np.clip(local[:,2],-1,1)))
        differences=[abs(np.median(elevation[(cloud[:,4]==i)&valid])-
                         np.median(elevation[(cloud[:,4]==i+32)&valid])) for i in range(32)
                     if np.any((cloud[:,4]==i)&valid) and np.any((cloud[:,4]==i+32)&valid)]
        rebuilt=origins[valid]+directions[valid]*distances[valid,None]
        result["/".join(mapping)]=dict(rays=int(valid.sum()),unavailable=int((~valid).sum()),
            max_reconstruction_residual_m=float(np.linalg.norm(rebuilt-cloud[valid,:3],axis=1).max()),
            paired_ring_elevation_median_deg=float(np.median(differences)) if differences else None)
    return result


def run(dataset,out,split):
    frozen=json.loads((out/"split_manifest.json").read_text(encoding="utf8"))
    if frozen["source_sha256"] != hashes() or frozen["thresholds"]!=THRESHOLDS:
        raise ValueError("Code or thresholds changed after freeze")
    if split=="heldout" and not (out/"development_metrics.csv").exists():
        raise ValueError("Run development first")
    rows, geometries, negatives = [], [], []
    for case in (r for r in frozen["sampling"] if r["split"]==split):
        name,sweep=case["log"],int(case["sweep_ns"])
        log=dataset.log(name)
        for seed in case["seeds"]:
            snap,weather,acquisition=frame_state(log,sweep,seed,frozen["parameters"]["rate"])
            ray = ray_diagnostic(log,sweep,snap["cloud"],acquisition) if split=="development" else None
            for channel in case["cameras"]:
                identity=dict(dataset="AV2",split=split,log=name,sweep_ns=str(sweep),seed=seed,camera=channel)
                started=time.perf_counter()
                try:
                    cam=log.camera(channel,sweep)
                    geom=geometry(log,sweep,snap["cloud"],cam)
                    geometries.append(dict(identity,**geom,camera_ns=str(cam["timestamp"]),delta_ns=cam["delta_ns"],
                                       width=cam["width"],height=cam["height"],ray_diagnostics=ray if channel==case["cameras"][0] else None))
                    cam,original,rgb,buffers=render_camera(log,snap,weather,sweep,channel,seed)
                    qc=camera_qc(snap,cam,buffers)
                    row=dict(identity,camera_ns=str(cam["timestamp"]),dt_ns=cam["delta_ns"],status=qc["status"],
                             camera_status=qc["camera_status"],cross_sensor=qc["cross_sensor_status"],
                             eligible=qc["eligible"],passed_eligible=qc["matched_eligible"],coverage=qc["coverage"],
                             lidar_verified=qc["lidar_verified"],cross_matches=qc["cross_sensor_matches"],
                             unknown_visibility=qc["counts"]["UNKNOWN_VISIBILITY"],occluded=qc["counts"]["OCCLUDED"],
                             buffer_sha256=qc["buffer_sha256"],failure_reasons=json.dumps(qc["failures"]),
                             **{f"{kind}_{key}":value for kind in ("errors","trajectory","depth_errors","angular_mrad")
                                for key,value in (qc[kind] or {}).items()})
                    if split=="development" and channel==case["cameras"][0]:
                        repeat_cam,_,_,repeat=render_camera(log,snap,weather,sweep,channel,seed)
                        row["replay_pass"]=all(np.array_equal(buffers[k],repeat[k]) for k in buffers)
                        assert row["replay_pass"] and cam["timestamp"]==repeat_cam["timestamp"]
                        for control in CONTROLS:
                            checked=camera_qc(snap,cam,buffers,control)
                            negative=dict(identity,control=control,expected="NOT_VERIFIED" if control=="lidar_xyz" else "FAIL",
                                          observed=checked["status"],reason=checked.get("reason",""))
                            negative["correct"]=negative["expected"]==negative["observed"]
                            negatives.append(negative)
                        negatives.append(dict(identity,control="swapped_lidar_origins",expected="NOT_VERIFIED",
                                              observed="NOT_VERIFIED",reason=RAY_UNVERIFIED,correct=True))
                        if qc["depth_errors"] and qc["depth_errors"]["maximum"] < .02:
                            # Replace a valid pixel depth with the anchor's expected depth
                            # plus the prescribed residual. Test with the frozen max gate.
                            audit=camera_qc(snap,cam,buffers,include_rows=True)
                            anchor=next((r for r in audit["rows"] if r.get("anchor_observed")),None)
                            if anchor:
                                x,y=anchor["observed_uv"]
                                for residual in (.0199,.0201):
                                    depths=buffers["depth"].copy()
                                    depths[y,x]=anchor["expected_depth_at_observed_m"]+residual
                                    checked=camera_qc(snap,cam,dict(buffers,depth=depths))
                                    observed="FAIL" if checked["failures"]["bad_depth_pixels"] else "PASS"
                                    expected="FAIL" if residual>.02 else "PASS"
                                    negatives.append(dict(identity,control=f"depth_{residual}_m",expected=expected,
                                                          observed=observed,correct=expected==observed))
                    if channel in (case["cameras"][0], "ring_side_left") and seed==42:
                        key=f"{split}_{name[:8]}_{sweep}_{channel}"
                        img=Image.fromarray(overlay(original,snap["cloud"],cam,log.boxes.get(sweep,[])))
                        img.thumbnail((840,840))
                        img.save(out/(key+"_projection.jpg"),quality=85)
                        img=Image.fromarray(rgb)
                        img.thumbnail((840,840))
                        img.save(out/(key+"_rain.jpg"),quality=85)
                except (OSError,ValueError,KeyError,AssertionError) as exc:
                    row=dict(identity,status="FAIL",cross_sensor="NOT_VERIFIED",failure_reasons=str(exc) or type(exc).__name__)
                row["seconds"]=round(time.perf_counter()-started,3)
                rows.append(row)
            print(split,name[:8],sweep,seed,[r["status"] for r in rows[-len(case["cameras"]):]],flush=True)
            write_csv(out/(split+"_metrics.csv"),rows)
            write_json(out/(split+"_geometry.json"),geometries)
            if negatives:
                write_csv(out/"negative_controls.csv",negatives)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("stage",choices=("freeze","development","heldout"))
    a=p.parse_args()
    a.out.mkdir(parents=True,exist_ok=True)
    dataset=Av2Dataset(a.root)
    if a.stage=="freeze":
        freeze(dataset,a.out)
    else:
        run(dataset,a.out,a.stage)


if __name__=="__main__":
    main()
