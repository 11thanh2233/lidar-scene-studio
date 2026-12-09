"""Independent reconstruction of simulated geometric first returns."""
from collections import Counter

import numpy as np
from scipy.spatial import cKDTree

# Numerical reconstruction tolerance for metre-valued float32 output, not sensor accuracy.
RETURN_TOLERANCE_M = 1e-4


def validate_lidar_returns(snap):
    hits = snap.get("rain_hits", {})
    audit = snap.get("rain_lidar_audit", {})
    claims = audit.get("returns", [])
    field = snap["rain"]
    cloud = snap.get("cloud")
    before = snap.get("rain_before_returns")
    owners = snap.get("ids")
    reference = snap.get("rain_ray_input")
    issues = []

    def result(rows):
        return dict(status="FAIL" if issues or any(r["lidar_status"]=="FAIL" for r in rows.values())
                    else "PASS" if rows else "NOT_VERIFIED",
                    reasons=issues, tolerance_m=RETURN_TOLERANCE_M, rows=rows)

    if cloud is None or before is None or owners is None or reference is None:
        issues.append("MISSING_LIDAR_PROVENANCE")
        return result({})
    original, provenance = reference
    if (cloud.ndim!=2 or before.shape!=cloud.shape or cloud.shape[1]<3
            or original.ndim!=2 or original.shape[1]<3 or owners.shape!=(len(cloud),)
            or provenance.shape!=(len(cloud),) or provenance.dtype.kind not in "iu"
            or ((provenance<0)|(provenance>=len(original))).any()):
        issues.append("INVALID_LIDAR_PROVENANCE")
        return result({})
    count = len(field["xyz"])

    def integer(value):
        return isinstance(value,(int,np.integer)) and not isinstance(value,(bool,np.bool_))

    if any(not integer(k) or not 1<=k<=count for k in hits):
        issues.append("INVALID_LIDAR_RAIN_ID")
    claim_ids = [r.get("id") for r in claims]
    if (any(not integer(k) or not 1<=k<=count for k in claim_ids)
            or len(claim_ids)!=len(set(claim_ids)) or set(claim_ids)!=set(hits)):
        issues.append("INCONSISTENT_LIDAR_RAIN_IDS")
    claim_by_id = {r["id"]:r for r in claims if integer(r.get("id"))}
    outputs = Counter(v for v in hits.values() if integer(v))
    if any(not integer(v) or not 0<=v<len(cloud) for v in hits.values()):
        issues.append("INVALID_RETURN_INDEX")
    if any(n>1 for n in outputs.values()):
        issues.append("DUPLICATE_RETURN_INDEX")
    changed = np.any(~((cloud==before)|(np.isnan(cloud)&np.isnan(before))),axis=1)
    if set(np.flatnonzero(changed)) != set(outputs):
        issues.append("UNEXPLAINED_LIDAR_OUTPUT_CHANGE")
    if not hits and not claims:
        return result({})

    beam = audit.get("beam", {})
    initial = beam.get("initial_radius_m", np.nan)
    divergence = beam.get("full_divergence_rad", np.nan)
    if (not np.isfinite([initial,divergence]).all()
            or initial<0 or not 0<=divergence<np.pi):
        issues.append("INVALID_BEAM_CONFIGURATION")
        return result({})

    lidar = snap["sensors"][0]
    transform = lidar["world"]
    delta = (lidar["timestamp"]-field["timestamp"])*1e-6
    centers = (field["xyz"]+delta*field["velocity"]-transform[:3,3])@transform[:3,:3]
    radius = np.asarray(field["diameter"])*.5
    if (not np.isfinite(centers).all() or not np.isfinite(radius).all()
            or (radius<=0).any() or not 0<=lidar["timestamp"]):
        issues.append("INVALID_LIDAR_PARTICLE_STATE")
        return result({})

    # Float64 geometry from original coordinates. Use production-precision unit
    # vectors for discrete nearest-beam assignment at ties, not for reconstruction.
    raw = original[:,:3]
    raw_ranges = np.linalg.norm(raw,axis=1)
    ranges = np.linalg.norm(raw.astype(np.float64),axis=1)
    surviving = np.linalg.norm(before[:,:3].astype(np.float64),axis=1)
    valid = np.flatnonzero(np.isfinite(ranges)&(ranges>1))
    if not len(valid):
        issues.append("NO_VALID_SOURCE_RAYS")
        return result({})
    norm = np.linalg.norm(centers,axis=1)
    _,nearest = cKDTree(raw[valid]/raw_ranges[valid,None]).query(
        centers/np.maximum(norm[:,None],1e-9))
    rays = valid[nearest]
    direction = raw[rays].astype(np.float64)/ranges[rays,None]
    along = np.sum(centers*direction,axis=1)
    perpendicular = np.linalg.norm(centers-along[:,None]*direction,axis=1)

    closest = np.full(len(original),-1,dtype=int)
    # Match the recorded first surviving range. Stable first-row tie resolution
    # is unnecessary for changed returns if equally near rows are indistinguishable.
    for index in np.argsort(np.linalg.norm(before[:,:3],axis=1))[::-1]:
        if np.isfinite(surviving[index]) and surviving[index]>0:
            closest[provenance[index]]=index
    output = closest[rays]
    safe = np.maximum(output,0)
    candidates = ((output>=0)&(owners[safe]==0)&(along>1)
                  &(perpendicular<=radius+initial+along*np.tan(divergence/2))
                  &(along+.05<ranges[rays])&(along+.05<surviving[safe]))
    winners = {}
    for i in sorted(np.flatnonzero(candidates),key=lambda i:along[i]):
        winners.setdefault(int(output[i]),int(i+1))
    if set(winners.values())!=set(hits):
        issues.append("INCONSISTENT_FIRST_RETURN_SET")

    rows = {}
    tolerance = RETURN_TOLERANCE_M
    for identity,index in hits.items():
        if not integer(identity) or not 1<=identity<=count:
            continue
        i = identity-1
        claim = claim_by_id.get(identity,{})
        errors = []
        expected = along[i]*direction[i]
        actual = None
        residual = actual_range = None
        source = int(rays[i])
        if not integer(index) or not 0<=index<len(cloud):
            errors.append("INVALID_RETURN_INDEX")
        else:
            xyz = cloud[index,:3].astype(np.float64)
            if np.isfinite(xyz).all():
                actual = xyz.tolist()
                residual = float(np.linalg.norm(xyz-expected))
                actual_range = float(np.linalg.norm(xyz))
                if residual>tolerance:
                    errors.append("LIDAR_XYZ_MISMATCH")
                if (abs(actual_range-along[i])>tolerance or actual_range<=1
                        or actual_range+.05>=min(ranges[source],surviving[index])):
                    errors.append("LIDAR_RANGE_MISMATCH")
            else:
                errors.append("NONFINITE_LIDAR_XYZ")
            if outputs[index]!=1:
                errors.append("DUPLICATE_RETURN_INDEX")
            if provenance[index]!=source or output[i]!=index:
                errors.append("WRONG_RAY_PROVENANCE")
            if owners[index]!=0:
                errors.append("PROTECTED_OBJECT_RAY")
            if winners.get(index)!=identity:
                errors.append("NOT_GEOMETRIC_FIRST_RETURN")
        claimed_direction = np.asarray(claim.get("ray_direction",[]))
        if (claim.get("original_ray_index")!=source or claim.get("ray_index")!=index
                or claimed_direction.shape!=(3,) or claimed_direction.dtype.kind not in "fiu"
                or not np.isfinite(claimed_direction).all()
                or np.linalg.norm(claimed_direction-direction[i])>1e-6):
            errors.append("WRONG_RECORDED_RAY_PROVENANCE")
        claimed_range = claim.get("range_m",np.nan)
        if not np.isfinite(claimed_range) or abs(claimed_range-along[i])>tolerance:
            errors.append("WRONG_RECORDED_RANGE")
        rows[identity] = dict(lidar_status="FAIL" if errors or issues else "PASS",
                              lidar_reasons=errors, lidar_return_xyz=actual,
                              lidar_expected_xyz=expected.tolist(),lidar_xyz_residual_m=residual,
                              lidar_perpendicular_m=float(perpendicular[i]),particle_radius_m=float(radius[i]),
                              lidar_expected_range_m=float(along[i]),lidar_actual_range_m=actual_range,
                              lidar_original_ray_index=source)
    return result(rows)
