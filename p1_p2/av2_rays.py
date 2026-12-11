"""Per-acquisition physical ray geometry for AV2 augmentation."""
from collections import Counter

import numpy as np
from scipy.spatial import cKDTree

from av2_adapter import NS, transform
from rain_lidar_integrity import RETURN_TOLERANCE_M


def box_intersections(origins, directions, lo, hi, limit):
    parallel = np.abs(directions) <= 1e-12
    reciprocal = 1 / np.where(parallel, 1., directions)
    a, b = (lo-origins)*reciprocal, (hi-origins)*reciprocal
    near = np.where(parallel, -np.inf, np.minimum(a,b)).max(axis=1)
    far = np.where(parallel, np.inf, np.maximum(a,b)).min(axis=1)
    return ((far >= np.maximum(near, 0.)) & (near <= limit)
            & ~(parallel & ((origins < lo) | (origins > hi))).any(axis=1))


def triangle_ranges(origins, directions, vertices, faces):
    v0, v1, v2 = np.moveaxis(vertices[faces], 1, 0)
    e1, e2 = v1-v0, v2-v0
    p = np.cross(directions[:, None], e2)
    det = np.sum(p*e1, axis=2)
    active = np.abs(det) > 1e-9
    inv = 1/np.where(active, det, 1.)
    t = origins[:, None]-v0
    u = np.sum(t*p, axis=2)*inv
    q = np.cross(t, e1)
    v = np.sum(directions[:, None]*q, axis=2)*inv
    distance = np.sum(e2*q, axis=2)*inv
    active &= (u >= 0.) & (v >= 0.) & (u+v <= 1.) & (distance > 0.)
    return np.where(active, distance, np.inf).min(axis=1)


def raycast(scene, rays, assets, poses, *, initial=None):
    from phase2b_validate import triangle_tree

    origins, directions, ranges, valid = rays
    indices = np.flatnonzero(valid)
    if initial is None:
        near = ranges[indices].copy()
        owners = np.zeros(len(indices), np.uint8)
        initial_cloud = scene.points
    else:
        initial_cloud, initial_ids = initial
        owners = initial_ids[indices].copy()
        near = ranges[indices].copy()
        hit = owners>0
        if hit.any():
            selected = indices[hit]
            near[hit] = np.einsum("ij,ij->i",initial_cloud[selected,:3]-origins[selected],directions[selected])
    new_hits = np.zeros(len(indices),bool)
    for pose in poses:
        asset = assets[pose["asset"]]
        tf = pose["transform"]
        r = tf[:3,:3]
        local_o = (origins[indices]-tf[:3,3])@r
        local_d = directions[indices]@r
        for part in asset.parts:
            if "_ray_tree" not in part:
                part["_ray_tree"] = triangle_tree(part["v"], part["f"])

            def visit(node, candidates):
                lo, hi, children = node
                idx = candidates[box_intersections(local_o[candidates], local_d[candidates],
                                                   lo, hi, near[candidates])]
                if not len(idx):
                    return
                if isinstance(children, list):
                    for child in children:
                        visit(child, idx)
                else:
                    for start in range(0,len(idx),256):
                        batch = idx[start:start+256]
                        distance = triangle_ranges(local_o[batch], local_d[batch], part["v"], children)
                        wins = distance+.015 < near[batch]
                        near[batch[wins]] = distance[wins]
                        owners[batch[wins]] = pose["object_id"]
                        new_hits[batch[wins]] = True

            visit(part["_ray_tree"], np.arange(len(indices)))
    out = initial_cloud.copy()
    owner = np.zeros(len(out), np.uint8)
    hit = owners > 0
    selected = indices[hit]
    changed = indices[new_hits]
    out[changed,:3] = origins[changed]+near[new_hits,None]*directions[changed]
    out[changed,3] = 0.
    owner[selected] = owners[hit]
    return out, owner


def apply_weather(weather, options, cloud, owners, rays, rng, *, road=None, moving=(), metrics=None):
    """Weather sampling uses each reconstructed range and keeps source row IDs."""
    model = options["model"]
    source = np.arange(len(cloud))
    if model == "none":
        return cloud, owners, source
    if model == "naive":
        keep = rng.random(len(cloud)) >= options["p"]
        out = cloud[keep].copy()
        out[:,:3] += rng.normal(0,.02,(len(out),3))
        return out, owners[keep], source[keep]
    origins, directions, _, valid = rays
    distance = np.linalg.norm(cloud[:,:3]-origins,axis=1)
    if model == "sensor":
        laser = cloud[:,4].astype(int)
        rings = np.unique(laser)
        dead = rng.choice(rings,min(int(options["rings"]),len(rings)),replace=False)
        center = rng.uniform(-180,180)
        azimuth = np.degrees(np.arctan2(directions[:,1],directions[:,0]))
        keep = ~valid | (~np.isin(laser,dead) & (np.abs((azimuth-center+180)%360-180)>options["sector"]/2))
        candidates = np.flatnonzero(keep & valid & (owners==0) & (distance>1.6))
        out = cloud[keep]
        if len(candidates) and options["ghosts"]:
            indices = rng.choice(candidates,int(options["ghosts"]),replace=True)
            ghosts = cloud[indices].copy()
            ghosts[:,:3] = origins[indices]+directions[indices]*rng.uniform(1.5,distance[indices])[:,None]
            ghosts[:,3] = 0.
            return np.vstack((out,ghosts)),np.r_[owners[keep],np.zeros(len(ghosts),np.uint8)],np.r_[source[keep],indices]
        return out,owners[keep],source[keep]
    extinction = 2*weather.rain_alpha(options["rate"]) if model=="rain" else 3/options["v"]
    transmission = np.exp(-extinction*distance)
    keep = ~valid | (rng.random(len(cloud)) < transmission)
    if model != "rain":
        return cloud[keep], owners[keep], source[keep]

    result = cloud.copy()
    result[valid,3] *= transmission[valid]
    wet_rng, spray_rng = (np.random.default_rng(seed) for seed in rng.integers(0,2**32,size=2))
    spray = options.get("spray",0.)
    eligible = (owners==0) & valid & keep
    spray_points = np.zeros(len(cloud),dtype=bool)
    if spray and moving:
        result,_ = weather.spray_points(result,moving,spray_rng,spray,origins=origins,
                                        directions=directions,susceptible=eligible)
        spray_points = np.any(result[:,:3]!=cloud[:,:3],axis=1)
    wet = options.get("wet",0.)
    wet_lost = np.zeros(len(cloud),dtype=bool)
    if wet and road is not None:
        ground = road & valid & (owners==0) & ~spray_points
        horizontal_range = np.linalg.norm((cloud[:,:3]-origins)[:,:2],axis=1)
        wet_lost = weather.wet_ground_loss(cloud[:,3],ground,horizontal_range,wet,wet_rng) & keep
        keep &= ~wet_lost
        result[ground,3] *= 1-weather.WET_DIM*wet
    if metrics is not None:
        metrics.update(wet_points_removed=int(wet_lost.sum()),spray_points=int(spray_points.sum()))
    return result[keep], owners[keep], source[keep]


def rain_returns(field, reference, before, owners, source, rays, times, ego):
    """Search observed beams in 5 ms buckets; test intersections at exact time."""
    origins, dirs, ranges, valid = rays
    xyz, velocities = field["xyz"], field["velocity"]
    inv = np.linalg.inv(ego)
    axes = (times-field["timestamp"])//5_000_000
    output = np.full(len(reference), -1, int)
    output[source] = np.arange(len(before))
    hit_by_ray = {}
    for head in (0,1):
        group = valid & (reference[:,4]//32==head)
        for slot in np.unique(axes[group]):
            idx = np.flatnonzero(group & (axes==slot))
            middle = (float(np.median(times[idx]-field["timestamp"])) / NS)
            origin = origins[idx].mean(0)
            center = transform(xyz+middle*velocities,inv)-origin
            unit = center/np.maximum(np.linalg.norm(center,axis=1,keepdims=True),1e-9)
            _, nearest = cKDTree(dirs[idx]).query(unit,k=min(len(idx),4))
            if nearest.ndim == 1:
                nearest = nearest[:,None]
            beam = idx[nearest]
            measured = output[beam]
            safe = np.maximum(measured,0)
            elapsed = (times[beam]-field["timestamp"])/NS
            centers = transform(xyz[:,None]+elapsed[:,:,None]*velocities[:,None],inv)-origins[beam]
            along = (centers*dirs[beam]).sum(axis=2)
            perpendicular = np.linalg.norm(centers-along[:,:,None]*dirs[beam],axis=2)
            limit = np.linalg.norm(before[safe,:3]-origins[beam],axis=2)
            valid_hit = ((measured>=0) & (owners[safe]==0) & (along>1)
                         & (along+.05<np.minimum(ranges[beam],limit))
                         & (perpendicular<=field["diameter"][:,None]/2))
            for i,j in zip(*np.nonzero(valid_hit)):
                ray, depth = int(beam[i,j]), float(along[i,j])
                if ray not in hit_by_ray or depth<hit_by_ray[ray][0]:
                    hit_by_ray[ray] = (depth,int(i)+1,float(perpendicular[i,j]))
    cloud = before.copy()
    hits, records = {}, []
    for ray,(depth,identity,perpendicular) in sorted(hit_by_ray.items(),key=lambda kv:kv[1][0]):
        if identity in hits:
            continue
        row = int(output[ray])
        cloud[row,:3] = origins[ray]+depth*dirs[ray]
        cloud[row,3] = 0
        hits[identity]=row
        records.append(dict(id=identity,ray_index=row,original_ray_index=ray,
                            range_m=depth,perpendicular_m=perpendicular))
    return cloud, hits, records


def verify_rain(snap, *, swapped=False):
    """Independently reconstruct a claimed hit from endpoint, calibration and time."""
    log, sweep, times, original, source = snap["av2_rays"]
    before, cloud, owners = snap["rain_before_returns"], snap["cloud"], snap["ids"]
    claims = snap["rain_lidar_audit"]["returns"]
    field, hits = snap["rain"], snap["rain_hits"]
    errors, rows = [], {}
    if len(claims)!=len(hits) or Counter(r["id"] for r in claims)!=Counter(hits.keys()):
        errors.append("RAIN_ID_PROVENANCE_MISMATCH")
    changed = np.flatnonzero(np.any(cloud!=before,axis=1))
    if len(set(hits.values()))!=len(hits) or set(changed)!=set(hits.values()):
        errors.append("UNEXPLAINED_LIDAR_OUTPUT_CHANGE")
    ego = log.pose(sweep)
    for claim in claims:
        identity, ray = claim["id"], claim["original_ray_index"]
        row = hits.get(identity,-1)
        if (not 1<=identity<=len(field["xyz"]) or not 0<=row<len(before) or
                not 0<=ray<len(original) or source[row]!=ray or claim["ray_index"]!=row):
            errors.append("WRONG_RAY_PROVENANCE")
            continue
        head = int(original[ray,4])//32
        if swapped:
            head = 1-head
        name = ("up_lidar","down_lidar")[head]
        at = log.pose(times[ray])
        origin_world = (at@log.extrinsics[name])[:3,3]
        origin = np.linalg.solve(ego[:3,:3],origin_world-ego[:3,3])
        endpoint = original[ray,:3].astype(float)
        ray_range = np.linalg.norm(endpoint-origin)
        unit = (endpoint-origin)/ray_range
        i = identity-1
        world = field["xyz"][i]+field["velocity"][i]*((int(times[ray])-field["timestamp"])/NS)
        offset = np.linalg.solve(ego[:3,:3],world-ego[:3,3])-origin
        depth = offset@unit
        expected = origin+depth*unit
        radius = field["diameter"][i]/2
        perpendicular = np.linalg.norm(np.cross(offset,unit))
        actual = cloud[row,:3].astype(float)
        residual = np.linalg.norm(actual-expected)
        observed = np.linalg.norm(actual-origin)
        reject = []
        if not np.isfinite(actual).all() or residual>RETURN_TOLERANCE_M:
            reject.append("LIDAR_XYZ_MISMATCH")
        if (not np.isfinite(observed) or abs(observed-depth)>RETURN_TOLERANCE_M
                or abs(depth-claim["range_m"])>RETURN_TOLERANCE_M):
            reject.append("LIDAR_RANGE_MISMATCH")
        if perpendicular>radius or depth<=1 or depth+.05>=min(ray_range,np.linalg.norm(before[row,:3]-origin)):
            reject.append("LIDAR_INTERSECTION_MISMATCH")
        elapsed = (int(times[ray])-field["timestamp"])/NS
        positions = ((field["xyz"]+elapsed*field["velocity"]-ego[:3,3])@ego[:3,:3])-origin
        ranges_at_ray = positions@unit
        distances_at_ray = np.linalg.norm(np.cross(positions,unit),axis=1)
        competitors = np.flatnonzero((ranges_at_ray>1)&(ranges_at_ray<depth-RETURN_TOLERANCE_M)
                                     &(distances_at_ray<=field["diameter"]/2))
        if any(j+1 not in hits or hits[j+1]==row for j in competitors):
            reject.append("COMPETING_NEARER_PARTICLE")
        if owners[row]:
            reject.append("PROTECTED_OBJECT_RAY")
        rows[identity] = dict(lidar_status="FAIL" if reject else "PASS",lidar_reasons=reject,
                              lidar_return_xyz=actual,lidar_expected_xyz=expected,lidar_xyz_residual_m=residual,
                              lidar_perpendicular_m=perpendicular,particle_radius_m=radius,
                              lidar_expected_range_m=depth,lidar_actual_range_m=observed,
                              lidar_original_ray_index=ray,lidar_head=name,
                              lidar_acquisition_ns=str(times[ray]),lidar_origin_xyz=origin)
    state = "FAIL" if errors or any(r["lidar_status"]=="FAIL" for r in rows.values()) else "PASS" if rows else "NOT_VERIFIED"
    return dict(status=state,reasons=errors,tolerance_m=RETURN_TOLERANCE_M,rows=rows)
