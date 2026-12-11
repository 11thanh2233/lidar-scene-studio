"""Independent OpenCV projection against the production rain ID/depth buffers."""
import base64
import csv
import hashlib
import io
import json
import zipfile

import numpy as np
from PIL import Image
from scipy.spatial.transform import Rotation

from rain_lidar_integrity import RETURN_TOLERANCE_M, validate_lidar_returns
from mesh_weather import RAIN_EXPOSURE_S, render_rain_particles
from sensor_proof import opencv_project, rain_field, controlled_field, physical_rain_returns
DEPTH_LIMIT_M = .02
STREAK_LIMIT_PX = 2.


def sha(data):
    return hashlib.sha256(data).hexdigest()


def distribution(values):
    if not len(values):
        return None
    a = np.asarray(values)
    return dict(count=len(a),mean=float(a.mean()),median=float(np.median(a)),
                rmse=float(np.sqrt(np.mean(a*a))),p95=float(np.percentile(a,95)),
                p99=float(np.percentile(a,99)),maximum=float(a.max()),
                within_05=float((a<=.5).mean()),within_1=float((a<=1).mean()),
                within_2=float((a<=2).mean()))


def buffer_binding(archive, channel, snap, *, isolated_fixture=False):
    if "binding" not in archive:
        return None if isolated_fixture else "MISSING_RAIN_BUFFER_BINDING"
    try:
        binding = archive["binding"]
        token = snap.get("info",{}).get("token")
        field = snap["rain"]["field_id"]
        timestamp = snap["sensors"][1][channel]["timestamp"]
        if (binding.shape!=(4,) or binding.dtype.kind!="U" or not isinstance(token,str)
                or not token or not isinstance(field,str) or not field
                or not isinstance(timestamp,(int,np.integer)) or timestamp<=0):
            return "MALFORMED_RAIN_BUFFER_BINDING"
        if binding.tolist()!=[token,field,channel,str(timestamp)]:
            return "STALE_RAIN_BUFFER"
    except (TypeError,ValueError,KeyError):
        return "MALFORMED_RAIN_BUFFER_BINDING"
    return None


def mesh_relation(mask, mesh_depth, x, y, z, anchor_owner, identity):
    """Use visible mesh pixels only. A nearby silhouette is within 8 px and 1 m."""
    if mask is None:
        return {}
    object_id = int(mask[y,x])
    if object_id:
        depth = float(mesh_depth[y,x])
        delta = float(z-depth)
        relation = "IN_FRONT" if delta<-.05 else "BEHIND" if delta>=0 else "DEPTH_MARGIN"
        return dict(mesh_object_id=object_id,mesh_depth_m=depth,rain_minus_mesh_depth_m=delta,
                    mesh_relation=relation,mesh_near=abs(delta)<=1.,
                    anchor_rain_id=int(anchor_owner),mesh_reference_uv=[int(x),int(y)],
                    mesh_anchor_observed=bool(anchor_owner==identity))
    h,w = mask.shape
    left,top = max(0,x-8),max(0,y-8)
    yy,xx = np.nonzero(mask[top:min(h,y+9),left:min(w,x+9)])
    yy,xx = yy+top,xx+left
    distances = (xx-x)**2+(yy-y)**2
    nearby = np.flatnonzero((distances<=64)&(np.abs(mesh_depth[yy,xx]-z)<=1.))
    if not len(nearby):
        return {}
    j = nearby[distances[nearby].argmin()]
    depth = float(mesh_depth[yy[j],xx[j]])
    return dict(mesh_object_id=int(mask[yy[j],xx[j]]),mesh_depth_m=depth,
                rain_minus_mesh_depth_m=float(z-depth),mesh_relation="NEAR_SILHOUETTE",
                mesh_near=True,anchor_rain_id=int(anchor_owner),
                mesh_reference_uv=[int(xx[j]),int(yy[j])],mesh_anchor_observed=bool(anchor_owner==identity))


def control_region(pixel, shape):
    y,x = map(int,pixel)
    h,w = shape
    return (slice(max(0,y-7),min(h,y+8)),slice(max(0,x-11),min(w,x+12)))


def encode_diagnostic_png(rgb):
    stream = io.BytesIO()
    Image.fromarray(rgb.astype(np.uint8)).save(stream,format="PNG")
    return base64.b64encode(stream.getvalue()).decode("ascii")


def compare_control_pixels(kind, pixel, region, before, after, changed_total):
    """Encode the same cropped array values before and after an in-memory control."""
    y,x = map(int,pixel)
    yy,xx = y-region[0].start,x-region[1].start
    if kind=="identity":
        def color(a):
            return np.stack([(a.astype(np.int64)*factor)%251 for factor in (37,71,131)],axis=-1)
    else:
        # Fixed palette on both sides so the depth shift is visible on the same scale.
        low = float(before[yy,xx])-3.
        def color(a):
            shade = np.where(np.isfinite(a),np.clip((a-low)/9.,0,1),0)
            return 255*np.stack((shade,shade*.85,shade*.62),axis=-1)
    changed = ~((before==after)|(np.isnan(before)&np.isnan(after)))
    corrupt = color(after)
    corrupt[changed] = (255,40,62)
    def sample(a):
        return int(a[yy,xx]) if kind=="identity" else float(a[yy,xx])
    return dict(kind=kind,pixel=[x,y],original=sample(before),corrupted=sample(after),
                crop_origin=[region[1].start,region[0].start],crop_pixel=[xx,yy],
                crop_size=[before.shape[1],before.shape[0]],changed_pixels=int(changed_total),
                original_png=encode_diagnostic_png(color(before)),corrupted_png=encode_diagnostic_png(corrupt))


def audit_camera(folder, channel, snap, control="correct", *, isolated_fixture=False, native_buffer=None, native_mesh=None):
    field = snap["rain"]
    lidar,cameras = snap["sensors"]
    camera = cameras[channel]
    path = folder/"rain.npz" if native_buffer is None else None
    def buffer_hash():
        return sha(path.read_bytes() if path is not None else native_buffer)
    try:
        with np.load(path if path is not None else io.BytesIO(native_buffer),allow_pickle=False) as archive:
            binding_error = buffer_binding(archive,channel,snap,isolated_fixture=isolated_fixture)
            if binding_error:
                return dict(status="FAIL",reason=binding_error,binding_status="FAIL",rows=[])
            bound = "binding" in archive
            ids,depth,scene_depth,measured = (archive[key] for key in ("ids","depth","scene_depth","measured"))
    except (OSError,ValueError,TypeError,KeyError,zipfile.BadZipFile):
        return dict(status="FAIL",reason="INVALID_RAIN_BUFFER",rows=[])
    if control=="lidar_xyz":
        if not snap["rain_hits"]:
            return dict(status="NOT_VERIFIED",reason="NO_LIDAR_RETURN_TO_SHIFT",rows=[])
        cloud = snap["cloud"].copy()
        for index in snap["rain_hits"].values():
            cloud[index,0] += 3
        snap = dict(snap,cloud=cloud)
    if "av2_rays" in snap:
        from av2_rays import verify_rain
        lidar_integrity = verify_rain(snap, swapped=control=="swapped_origins")
    else:
        lidar_integrity = (validate_lidar_returns(snap) if not isolated_fixture or snap.get("rain_hits")
                           else dict(status="NOT_VERIFIED",reasons=[],rows={}))
    lidar_rows = lidar_integrity.pop("rows")
    if ids.ndim!=2 or any(a.shape!=ids.shape for a in (depth,scene_depth,measured)):
        return dict(status="FAIL",reason="INCONSISTENT_BUFFER_SHAPES",rows=[])
    diagnostic = None
    if control in ("id","depth"):
        pixels = np.flatnonzero(ids>0)
        if len(pixels):
            pixel = np.unravel_index(pixels[0],ids.shape)
            region = control_region(pixel,ids.shape)
            if control=="id":
                before = ids[region].copy()
                ids[pixel] = len(field["xyz"])+1
                diagnostic = compare_control_pixels("identity",pixel,region,before,ids[region],1)
                diagnostic["valid_range"] = [1,len(field["xyz"])]
            else:
                before = depth[region].copy()
                affected = ids>0
                values = depth[affected]
                shifted = values+3
                depth[affected] = shifted
                changed = np.count_nonzero(~((values==shifted)|(np.isnan(values)&np.isnan(shifted))))
                diagnostic = compare_control_pixels("depth",pixel,region,before,depth[region],changed)
                diagnostic["rain_id"] = int(ids[pixel])
    visible = ids != 0
    integrity = dict(invalid_id_pixels=int(((ids<0)|(ids>len(field["xyz"]))).sum()),
                     invalid_depth_pixels=int((visible&(~np.isfinite(depth)|(depth<=0))).sum()),
                     orphan_depth_pixels=int((~visible&np.isfinite(depth)).sum()))
    if ids.dtype.kind not in "ui" or any(integrity.values()):
        return dict(status="FAIL",reason="RAIN_BUFFER_INTEGRITY",integrity=integrity,rows=[],
                    control=control,field_id=field["field_id"],camera=channel,
                    binding_status="PASS" if bound else "ISOLATED_FIXTURE",
                    buffer_sha256=buffer_hash(),diagnostic=diagnostic)
    h,w = ids.shape
    mask = mesh_depth = None
    if native_mesh is not None:
        mask, mesh_depth = native_mesh
    elif folder is not None and snap.get("info",{}).get("poses") and (folder/"depth.npz").is_file():
        with np.load(folder/"depth.npz",allow_pickle=False) as z_buffer:
            mesh_depth = z_buffer["visible_depth_m"]
        with Image.open(folder/"mask.png") as mask_image:
            mask = np.asarray(mask_image)
    if mask is not None and (mask.shape!=ids.shape or mesh_depth.shape!=ids.shape
                             or not np.array_equal(np.isfinite(mesh_depth),mask>0)):
        return dict(status="FAIL",reason="MESH_INSTANCE_DEPTH_MISMATCH",rows=[])
    ray_particles = snap.get("rain_lidar_audit",{}).get("particles",{})
    ray_reasons = ray_particles.get("reason",())
    transform = np.linalg.inv(camera["world"])
    intrinsics = camera["K"].copy()
    if (intrinsics.shape!=(3,3) or not np.isfinite(intrinsics).all()
            or min(intrinsics[0,0],intrinsics[1,1])<=0):
        return dict(status="FAIL",reason="INVALID_INTRINSICS",rows=[])
    timestamp_hz = lidar.get("timestamp_hz",1e6)
    dt = (camera["timestamp"]-field["timestamp"])/timestamp_hz
    world = field["xyz"]+dt*field["velocity"]
    world_lidar = field["xyz"]+(lidar["timestamp"]-field["timestamp"])/timestamp_hz*field["velocity"]
    timestamps = (dict(reference_ns=str(field["timestamp"]), lidar_ns=str(lidar["timestamp"]),
                       camera_ns=str(camera["timestamp"])) if timestamp_hz == 1_000_000_000
                  else dict(reference_us=field["timestamp"],lidar_us=lidar["timestamp"],camera_us=camera["timestamp"]))
    if control=="intrinsics":
        intrinsics[0,2] += 35
    elif control=="extrinsics":
        transform[:3,:] = Rotation.from_euler("y",4,degrees=True).as_matrix()@transform[:3,:]
    elif control=="timestamp":
        world = world+.15*field["velocity"]
    start,z = opencv_project(world,transform,intrinsics)
    end,z_end = opencv_project(world+RAIN_EXPOSURE_S*field["velocity"],transform,intrinsics)
    xyz_camera = world@transform[:3,:3].T+transform[:3,3]
    yy,xx = np.nonzero(ids)
    order = np.argsort(ids[yy,xx],kind="stable")
    ordered_ids = ids[yy[order],xx[order]]
    offsets = np.searchsorted(ordered_ids,np.arange(len(z)+2))
    errors,all_visible_errors,segments,depth_errors = [],[],[],[]
    rows = []
    coverage_good = 0
    eligible = 0
    missing_streaks = 0
    invalid_projection_pixels = 0
    for i in range(len(z)):
        identity = i+1
        first,last = start[i],end[i]
        valid = min(z[i],z_end[i])>.3 and np.isfinite([first,last]).all()
        central = valid and (first>=-.5).all() and (first<[w-.5,h-.5]).all()
        selected = order[offsets[identity]:offsets[identity+1]]
        actual = np.column_stack((xx[selected],yy[selected]))
        status = "OUT_OF_FRAME"
        predicted = None
        observed = None
        relation = {}
        if len(actual) and not valid:
            invalid_projection_pixels += len(actual)
        if central:
            x,y = pixel = np.rint(first).astype(int)
            actual_owner = ids[y,x]
            relation = mesh_relation(mask,mesh_depth,x,y,z[i],actual_owner,identity)
            if measured[y,x] and scene_depth[y,x] <= z[i]+.05:
                status = "OCCLUDED"
            elif actual_owner not in (0,identity) and depth[y,x] < z[i]-.001:
                status = "OCCLUDED"
            elif not measured[y,x]:
                status = "UNKNOWN_VISIBILITY"
            else:
                status = "FAIL"
                eligible += 1
                predicted = True
                missing_streaks += int(not len(actual))
        detail = {}
        if len(actual) and valid:
            delta = last-first
            length = float(np.linalg.norm(delta))
            closest = int(np.linalg.norm(actual-first,axis=1).argmin())
            p = actual[closest]
            end_index = int(np.linalg.norm(actual-last,axis=1).argmin())
            chord = actual[end_index]-p
            factors = np.clip(((actual-first)@delta)/max(length**2,1e-12),0,1)
            residual = np.linalg.norm(actual-(first+factors[:,None]*delta),axis=1)
            observed = p.tolist()
            anchor_error = float(np.linalg.norm(p-first))
            all_visible_errors.append(anchor_error)
            anchor_seen = central and np.array_equal(p,pixel)
            sample_depth = z[i]+factors*(z_end[i]-z[i])
            depth_error = np.abs(depth[actual[:,1],actual[:,0]]-sample_depth)
            ox,oy = np.rint(last).astype(int)
            endpoint_seen = 0<=ox<w and 0<=oy<h and ids[oy,ox]==identity
            direction = (float(np.rad2deg(np.arccos(np.clip(chord@delta/(np.linalg.norm(chord)*length),-1,1))))
                         if length>=3 and np.linalg.norm(chord)>0 else None)
            detail = dict(error_px=anchor_error,observed_depth_m=float(depth[p[1],p[0]]),
                          expected_depth_at_observed_m=float(sample_depth[closest]),
                          observed_rain_id=int(ids[p[1],p[0]]),
                          anchor_observed=bool(anchor_seen),end_observed=bool(endpoint_seen),
                          end_error_px=float(np.linalg.norm(actual[end_index]-last)) if endpoint_seen else None,
                          expected_length_px=length,observed_length_px=float(np.linalg.norm(chord)),
                          direction_error_deg=direction,trajectory_mean_px=float(residual.mean()),
                          trajectory_max_px=float(residual.max()),depth_mae_m=float(depth_error.mean()),depth_max_m=float(depth_error.max()),
                          id_agrees=bool(np.all(ids[actual[:,1],actual[:,0]]==identity)))
            segments.extend(residual.tolist())
            depth_errors.extend(depth_error.tolist())
            if anchor_seen or control!="correct":
                errors.append(anchor_error)
            if predicted:
                status = "PASS" if (anchor_seen and anchor_error<=2 and
                                    depth_error.max()<=DEPTH_LIMIT_M and residual.max()<=STREAK_LIMIT_PX) else "FAIL"
                coverage_good += int(status=="PASS")
        lidar_detail = lidar_rows.get(identity,dict(
            lidar_status=("FAIL" if identity in snap["rain_hits"] else "NOT_DETECTED")))
        if len(ray_reasons)==len(z):
            lidar_detail.setdefault("lidar_original_ray_index",int(ray_particles["ray_index"][i]))
            lidar_detail.setdefault("lidar_perpendicular_m",float(ray_particles["perpendicular_m"][i]))
        cross_sensor = "NOT_VERIFIED"
        if lidar_detail["lidar_status"]=="FAIL":
            cross_sensor = "FAIL"
        elif (bound and lidar_integrity["status"]=="PASS" and lidar_detail["lidar_status"]=="PASS"
              and status!="OCCLUDED" and detail.get("anchor_observed") and detail.get("id_agrees")
              and detail.get("error_px",np.inf)<=2
              and detail.get("trajectory_max_px",np.inf)<=STREAK_LIMIT_PX
              and detail.get("depth_max_m",np.inf)<=DEPTH_LIMIT_M):
            cross_sensor = "PASS"
        rows.append(dict(id=identity,field_id=field["field_id"],camera=channel,status=status,
                         world_reference_xyz=field["xyz"][i].tolist(),world_camera_xyz=world[i].tolist(),
                         world_lidar_xyz=world_lidar[i].tolist(),lidar_xyz=field["local"][i].tolist(),
                         camera_xyz=xyz_camera[i].tolist(),velocity=field["velocity"][i].tolist(),
                         diameter_m=float(field["diameter"][i]),delta_ms=dt*1e3,**timestamps,
                         expected_uv=first.tolist() if valid else None,expected_end_uv=last.tolist() if valid else None,
                         observed_uv=observed,expected_depth_m=float(z[i]),visible_pixels=len(actual),
                         cross_sensor=cross_sensor,
                         lidar_model_reason=str(ray_reasons[i]) if len(ray_reasons)==len(z) else None,
                         **lidar_detail,**detail,**relation))
    error_metrics = distribution(errors)
    depth_metrics = distribution(depth_errors)
    trajectory = distribution(segments)
    failures = dict(missing_expected_streaks=missing_streaks,invalid_projection_pixels=invalid_projection_pixels,
                    bad_depth_pixels=int((np.asarray(depth_errors)>DEPTH_LIMIT_M).sum()),
                    bad_trajectory_pixels=int((np.asarray(segments)>STREAK_LIMIT_PX).sum()))
    coverage = coverage_good/eligible if eligible else None
    status = ("FAIL" if any(failures.values()) else "NOT_VERIFIED" if not error_metrics or not eligible else
              "PASS" if error_metrics["mean"]<=1 and error_metrics["p95"]<=2 and coverage>=.95 else "FAIL")
    if control in ("intrinsics","extrinsics","timestamp") and error_metrics:
        status = "FAIL" if error_metrics["mean"]>1 or error_metrics["p95"]>2 else "NOT_VERIFIED"
    camera_status = status
    if status=="FAIL" or lidar_integrity["status"]=="FAIL":
        status = "FAIL"
        for row in rows:
            if row["cross_sensor"]=="PASS":
                row["cross_sensor"] = "FAIL"
    observed_count = int(len(np.unique(ordered_ids)))
    return dict(status=status,control=control,field_id=field["field_id"],width=w,height=h,
                controlled=bool(field.get("controlled")),
                calibration=dict(lidar=lidar,camera=camera,world_to_camera_used=transform,
                                 intrinsics_used=intrinsics,timestamp_adjustment_us=150000 if control=="timestamp" else 0),
                limits=dict(depth_m=DEPTH_LIMIT_M,trajectory_px=STREAK_LIMIT_PX,
                            anchor_px=2.,lidar_return_m=RETURN_TOLERANCE_M),
                exposure_ms=RAIN_EXPOSURE_S*1e3,generated=len(z),observed=observed_count,
                eligible=eligible,matched_eligible=coverage_good,unmatched_eligible=eligible-coverage_good,
                coverage=coverage,counts={s:sum(r["status"]==s for r in rows) for s in
                ("PASS","FAIL","OUT_OF_FRAME","OCCLUDED","UNKNOWN_VISIBILITY")},
                errors=error_metrics,all_visible_errors=distribution(all_visible_errors),
                non_anchor_observations=len(all_visible_errors)-sum(r.get("anchor_observed",False) for r in rows),
                visible_unknown=sum(r["status"]=="UNKNOWN_VISIBILITY" and r["visible_pixels"]>0 for r in rows),
                visible_over_2_px=[r["id"] for r in rows if r.get("error_px",0)>2],
                trajectory=trajectory,depth_errors=depth_metrics,integrity=integrity,failures=failures,
                camera_status=camera_status,binding_status="PASS" if bound else "ISOLATED_FIXTURE",
                lidar_integrity=lidar_integrity,lidar_returns=len(snap["rain_hits"]),
                lidar_verified=sum(r["lidar_status"]=="PASS" for r in rows),
                lidar_protected=sum(r["lidar_model_reason"]=="PROTECTED_OBJECT_RAY" for r in rows),
                mesh_relations={label:sum(r.get("mesh_relation")==label for r in rows)
                                for label in ("IN_FRONT","BEHIND","DEPTH_MARGIN","NEAR_SILHOUETTE")},
                cross_sensor_matches=sum(r["cross_sensor"]=="PASS" for r in rows),
                buffer_sha256=buffer_hash(),diagnostic=diagnostic,rows=rows)


def rain_replay(folder, channel, snap):
    field = snap["rain"]
    lidar,cameras = snap["sensors"]
    key = field["identity"]
    again = rain_field(lidar,key["frame"],key["scene"],key["weather"],key["seed"])
    if field.get("controlled"):
        from PIL import Image
        with Image.open(snap["scene"].frame["cams"]["CAM_FRONT"]["path"]) as image:
            again = controlled_field(again,snap["sensors"],snap["scene"].points,*image.size)
    same_field = again["field_id"]==field["field_id"] and all(np.array_equal(again[k],field[k])
                 for k in ("xyz","local","velocity","diameter"))
    cloud = snap["rain_before_returns"].copy()
    hits = physical_rain_returns(again,cloud,snap["ids"],reference=snap["rain_ray_input"])
    with np.load(folder/"rain.npz",allow_pickle=False) as source:
        binding_error = buffer_binding(source,channel,snap)
        if binding_error:
            return dict(status="FAIL",reason=binding_error,binding_status="FAIL")
        alpha = np.zeros_like(source["streak_intensity"])
        ids,depth = render_rain_particles(again,cameras[channel],source["scene_depth"],alpha)
        same = dict(field=bool(same_field),rain_ids=bool(np.array_equal(ids,source["ids"])),
                    rain_depth=bool(np.array_equal(depth,source["depth"])),
                    streak_intensity=bool(np.array_equal(alpha,source["streak_intensity"])),
                    lidar_cloud=bool(np.array_equal(cloud,snap["cloud"])),lidar_rain_ids=hits==snap["rain_hits"])
    return dict(status=("FAIL" if not all(same.values()) else "PASS" if ids.any() else "NOT_VERIFIED"),exact=same,
                buffer_hashes={key:sha(value.tobytes()) for key,value in
                               (("ids",ids),("depth",depth),("streak_intensity",alpha))})


def export_snapshot(folder,snap):
    field = snap["rain"]
    lidar,cameras = snap["sensors"]
    stream = io.BytesIO()
    with zipfile.ZipFile(stream,"w",zipfile.ZIP_DEFLATED,compresslevel=1) as archive:
        def json_file(path,data):
            archive.writestr(path,json.dumps(data,default=lambda o:o.tolist(),ensure_ascii=False,allow_nan=False))
        json_file("rain_field.json",field["identity"]|dict(field_id=field["field_id"],validity_us=field["validity_us"],
                                                           controlled=bool(field.get("controlled"))))
        json_file("calibration.json",dict(lidar=lidar,cameras=cameras))
        if snap.get("diagnostic_mode"):
            json_file("diagnostic.json",dict(mode=snap["diagnostic_mode"],source_token=snap["source_token"],
                      token=snap["info"]["token"],poses=snap["info"]["poses"],training_export_allowed=False))
        lidar_audit = snap["rain_lidar_audit"].copy()
        diagnostic = lidar_audit.pop("particles",{})
        lidar_audit["returns"] = [r|dict(xyz=snap["cloud"][r["ray_index"],:3].tolist())
                                 for r in lidar_audit.get("returns",[])]
        json_file("rain_lidar.json",lidar_audit)
        rays=io.StringIO()
        raywriter=csv.writer(rays)
        raywriter.writerow(("rain_id","original_ray_index","direction_x","direction_y","direction_z",
                            "perpendicular_m","forward_range_m","particle_radius_m","first_surface_range_m","reason"))
        if diagnostic:
            for i in range(len(diagnostic["reason"])):
                raywriter.writerow((i+1,diagnostic["ray_index"][i],*diagnostic["direction"][i],
                                    diagnostic["perpendicular_m"][i],diagnostic["forward_range_m"][i],
                                    diagnostic["radius_m"][i],diagnostic["surface_range_m"][i],diagnostic["reason"][i]))
        archive.writestr("rain_ray_diagnostics.csv",rays.getvalue())
        pre,indices=snap["rain_ray_input"]
        packed=io.BytesIO()
        np.savez_compressed(packed,pre_weather=pre,output_to_original=indices,
                            before_geometric_rain=snap["rain_before_returns"],after=snap["cloud"],
                            object_ids=snap["ids"],
                            rain_ids=np.asarray(sorted(snap["rain_hits"]),dtype=np.int32),
                            rain_indices=np.asarray([snap["rain_hits"][i] for i in sorted(snap["rain_hits"])],dtype=np.int32))
        archive.writestr("lidar_inputs_outputs.npz",packed.getvalue())
        particles = io.StringIO()
        writer = csv.writer(particles)
        writer.writerow(("field_id","rain_id","reference_us","world_x_m","world_y_m","world_z_m",
                         "vel_x_mps","vel_y_mps","vel_z_mps","diameter_m"))
        writer.writerows((field["field_id"],i+1,field["timestamp"],*xyz,*velocity,diameter)
                         for i,(xyz,velocity,diameter) in enumerate(zip(field["xyz"],field["velocity"],field["diameter"])))
        archive.writestr("rain_particles.csv",particles.getvalue())
        hashes = {}
        for channel in cameras:
            for name in ("rain.npz","mask.png","depth.npz","original.png","after.png"):
                source = folder/channel/name
                if source.is_file():
                    data = source.read_bytes()
                    path = f"buffers/{channel}/{name}"
                    hashes[path] = sha(data)
                    archive.writestr(path,data)
        json_file("buffer_manifest.json",dict(sha256=hashes,units="metres; image origin top-left; timestamps µs",
                  rain_npz=dict(ids="int32, 0=background",depth="float32, camera z; inf=absent",
                                scene_depth="float32 camera z, includes inferred background",
                                measured="bool projected LiDAR tile or visible mesh depth",
                                streak_intensity="uint8 before compositing")))
    return stream.getvalue()
