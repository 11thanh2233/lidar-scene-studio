"""Weather augmentation for a synchronized truck mesh snapshot."""
import cv2
import numpy as np
from scipy.ndimage import distance_transform_edt

import p2_render as p2
from sensor_proof import camera_particle_state
RAIN_EXPOSURE_S = .008
# Clients cache rendered camera images under this key: it changes whenever the code that draws them changes.
RENDER_VERSION = __import__("hashlib").sha256(b"".join(
    (__import__("pathlib").Path(__file__).with_name(f)).read_bytes() for f in
    ("mesh_weather.py","p2_render.py","phase2b_validate.py","phase2c_review_backend.py","manual_mesh.py",
     "animal_donors.py","phase2c_asset.py"))).hexdigest()[:12]


def weather_scan(app, scene, poses, cloud, owners, counts, options, seed, provenance=None):
    if options["model"] == "none":
        return cloud, owners, counts
    boxes = scene.frame["boxes"] + [pose["box"] for pose in poses]
    # The existing weather engine preserves extra columns of every return.
    tagged = np.column_stack((cloud, np.arange(len(cloud), dtype=cloud.dtype)))
    out, _ = app.weather.simulate(tagged, boxes, rng=np.random.default_rng(seed), **options)
    indices = out[:, -1].astype(int)
    ids = owners[indices].copy()
    # Scattered returns and rain clutter must not inherit the truck instance.
    ids[np.linalg.norm(out[:, :3]-cloud[indices, :3], axis=1) > .12] = 0
    out = np.ascontiguousarray(out[:, :-1])
    if provenance is not None:
        provenance[id(out)] = (cloud,indices)
    updated = []
    for pose, row in zip(poses, counts):
        idx = np.flatnonzero(ids==row["id"])
        ids[idx[~scene.core.in_box(out[idx],pose["box"],.08)]] = 0
        retained = out[ids==row["id"]]
        if not len(retained):
            raise ValueError("WEATHER_REMOVED_ALL_TRUCK_RETURNS")
        updated.append(dict(row,returns_before_weather=row["accepted_returns"],
                            accepted_returns=len(retained),rings=len(np.unique(retained[:,4]))))
    return out,ids,updated


def wet_road(rgb, xy, z, is_road, tile, cells, depth, mesh_depth, wet):
    road_depth = np.full_like(cells,np.inf)
    rx,ry = xy[is_road].T
    np.minimum.at(road_depth,(ry//tile,rx//tile),z[is_road])
    supported = np.isfinite(road_depth) & (road_depth<=cells+.6)
    # Fill gaps between LiDAR scan rows only where no nearer surface was measured.
    bridged = cv2.morphologyEx(supported.astype(np.uint8),cv2.MORPH_CLOSE,
                              np.ones((7,3),np.uint8)).astype(bool)
    supported |= bridged & ~np.isfinite(cells)
    # Below the nearest road return the LiDAR sees no ground (blind zone around the ego car); the road continues
    # there, so wet it too wherever no nearer surface was measured, instead of leaving dry rectangles at the bottom.
    supported |= np.logical_or.accumulate(supported,axis=0) & ~np.isfinite(cells)
    h,w = rgb.shape[:2]
    weight = cv2.resize(supported.astype(np.float32),(w,h),interpolation=cv2.INTER_LINEAR)
    weight = cv2.GaussianBlur(weight,(0,0),max(1.,w/120))   # wide enough to hide the 8 px tile grid
    if mesh_depth is not None:
        weight[np.isfinite(mesh_depth)] = 0
    luminance = cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY)
    # Darkened diffuse asphalt with broad glancing highlights. Bright markings
    # keep most of their contrast; the shader does not invent mirror imagery.
    darkening = .26*wet*weight*(1-np.clip((luminance-125)/135,0,.85))
    glancing = .13*wet*weight*np.clip((depth-5)/30,0,1)
    return rgb*(1-darkening[:,:,None])+glancing[:,:,None]*np.maximum(np.array([157,171,187])-rgb,0)


def road_spray(rgb, cam, depth, boxes, vehicles, strength):
    h,w = depth.shape
    focal = float(np.asarray(cam["K"])[0,0])
    opacity = np.zeros_like(depth)
    for b in boxes:
        if b["label"].lower() not in vehicles or not b.get("moving",True):
            continue
        c,s = np.cos(b["yaw"]),np.sin(b["yaw"])
        floor = b["z"]-b["height"]/2
        for distance in (.6,1.5,2.8,4.4,6.1):
            back = b["length"]/2+distance
            center = p2.m.camera_xyz(np.array([[b["x"]-back*c,b["y"]-back*s,
                                                  floor+.17+.052*distance]]),cam)
            d = center[0,2]
            if d<=1:
                continue
            x,y = p2.m.uv(center,cam)[0]
            sx = max(1.,focal*(.29*b["width"]+.07*distance)/d)
            sy = max(1.,focal*(.14+.049*distance)/d)
            l,r = max(0,int(x-3*sx)),min(w,int(x+3*sx)+1)
            t,f = max(0,int(y-3*sy)),min(h,int(y+3*sy)+1)
            if r<=l or f<=t:
                continue
            yy,xx = np.ogrid[t:f,l:r]
            puff = np.exp(-.5*(((xx-x)/sx)**2+((yy-y)/sy)**2))
            # A nearer depth return blocks the spray. Preserve the RGB mask
            # and annotation arrays even where spray is in front of the mesh.
            visibility = np.clip((depth[t:f,l:r]-d+.25)/.65,0,1)
            alpha = puff*visibility*(.33*strength*np.exp(-distance/4))
            opacity[t:f,l:r] = 1-(1-opacity[t:f,l:r])*(1-alpha)
    return rgb*(1-opacity[:,:,None])+np.array([190,198,205])*opacity[:,:,None]


def render_rain_particles(rain, camera, depth, streaks):
    xyz, transform = camera_particle_state(rain,camera)
    start = xyz @ transform[:3,:3].T + transform[:3,3]
    # 8 ms is a fixed exposure approximation, since per-image shutter time
    # is not available in nuScenes. Diameter affects streak opacity.
    end = start + RAIN_EXPOSURE_S*(rain["velocity"] @ transform[:3,:3].T)
    K = camera["K"]
    h,w = depth.shape
    ids = np.zeros((h,w),np.int32)
    hit_depth = np.full((h,w),np.inf,np.float32)
    valid = np.flatnonzero((start[:,2]>.3)&(end[:,2]>.3))
    aa = start[valid] @ K.T
    bb = end[valid] @ K.T
    uv = np.rint(aa[:,:2]/aa[:,2,None]).astype(int)
    tails = np.rint(bb[:,:2]/bb[:,2,None]).astype(int)
    for i,(x,y),(u,v) in zip(valid,uv,tails):
        z = start[i,2]
        if not (0<=x<w and 0<=y<h):
            continue
        n = min(96,max(abs(u-x),abs(v-y))+1)
        xs = np.rint(np.linspace(x,u,n)).astype(int)
        ys = np.rint(np.linspace(y,v,n)).astype(int)
        inside = (xs>=0)&(xs<w)&(ys>=0)&(ys<h)
        xs,ys = xs[inside],ys[inside]
        zz = np.linspace(z,end[i,2],n)[inside]
        shown = (zz+.05<depth[ys,xs])&(zz<hit_depth[ys,xs])
        xs,ys,zz = xs[shown],ys[shown],zz[shown]
        ids[ys,xs] = i+1
        hit_depth[ys,xs] = zz
        streaks[ys,xs] = np.uint8(np.clip(90+35000*rain["diameter"][i],0,255))
    return ids,hit_depth


def weather_rgb(image, cam, original_cloud, mesh_depth, options, seed, *, ground=None, boxes=(), vehicles=(),
                rain=None,camera_sensor=None,proof=None):
    mode = options["model"]
    if mode not in ("fog","rain"):
        return image
    h,w = image.shape[:2]
    tile = 8
    cells = np.full(((h+tile-1)//tile,(w+tile-1)//tile),np.inf,np.float32)
    # Project once; keep each projected point paired with its ground evidence.
    camera_points = p2.m.camera_xyz(original_cloud[:,:3],cam)
    indices = np.where(camera_points[:,2]>1.)[0]
    xy = np.rint(p2.m.uv(camera_points[indices],cam)).astype(int)
    inside = ((xy>=0)&(xy<[w,h])).all(axis=1)
    xy,indices = xy[inside],indices[inside]
    z = camera_points[indices,2]
    np.minimum.at(cells,(xy[:,1]//tile,xy[:,0]//tile),z)
    supported = np.isfinite(cells)
    far = float(np.clip(np.percentile(z,95),35,120)) if len(z) else 65.
    measured_cells = cells
    if supported.any():
        distance,nearest = distance_transform_edt(~supported,return_indices=True)
        cells = np.where(distance<=5,cells[tuple(nearest)],far)
    else:
        cells = np.full_like(cells,far)
    # Sparse LiDAR rows give a blocky nearest-filled grid; smooth it in log depth so fog/haze has no tile seams.
    cells = np.exp(cv2.GaussianBlur(np.log(np.maximum(cells,1.)),(0,0),6.)).astype(np.float32)
    depth = cv2.resize(cells,(w,h),interpolation=cv2.INTER_LINEAR)
    if mesh_depth is not None:
        depth = np.where(np.isfinite(mesh_depth),mesh_depth,depth)
    rgb = image.astype(np.float32)
    if mode=="fog":
        transmission = np.exp(-3*np.clip(depth,0,120)/options["v"])[:,:,None]
        rgb = rgb*transmission + np.array([218,224,229])*(1-transmission)
    else:
        strength = min(1.,options["rate"]/75.)
        wet = options.get("wet",0.)
        if wet and ground is not None:
            xy_ground = original_cloud[indices,:2]
            drivable = ground.exact(xy_ground,False) if ground.exact is not None else ground._lookup(ground.road,xy_ground)
            is_road = (np.abs(ground.h[indices])<.18)&drivable
            rgb = wet_road(rgb,xy,z,is_road,tile,measured_cells,depth,mesh_depth,wet)
        if options.get("spray",0.):
            rgb = road_spray(rgb,cam,depth,boxes,vehicles,options["spray"]*np.sqrt(strength))
        transmission = np.exp(-.0025*strength*np.clip(depth,0,120))[:,:,None]
        rgb = (rgb*transmission + np.array([174,184,194])*(1-transmission))*(1-.12*strength)
        # Overcast grade: rain falls from cloud, so drop saturation and sunlit contrast with the rate.
        # 25 mm/h is already heavy rain (> 7.6 mm/h), so the grade saturates there.
        overcast = min(1.,np.sqrt(options["rate"]/25.))
        grey = rgb.mean(axis=2,keepdims=True)
        rgb = rgb*(1-.55*overcast) + grey*(.55*overcast)
        rgb = (rgb-grey.mean())*(1-.35*overcast) + grey.mean()*(1-.15*overcast)
        streaks = np.zeros((h,w),np.uint8)
        rng = np.random.default_rng(seed)
        # Keep streaks visible when a full camera frame is reduced to a UI tile.
        count = int(850*strength*w*h/(1600*900))
        scale = w/1600
        if rain is not None and camera_sensor is not None:
            ids,particle_depth = render_rain_particles(rain,camera_sensor,depth,streaks)
            if proof is not None:
                evidence = cv2.resize(supported.astype(np.uint8),(w,h),interpolation=cv2.INTER_NEAREST)>0
                if mesh_depth is not None:
                    evidence |= np.isfinite(mesh_depth)
                proof.update(ids=ids,depth=particle_depth,scene_depth=depth,measured=evidence,
                             streak_intensity=streaks)
        else:
            for x,y in zip(rng.integers(0,w,count),rng.integers(0,h,count)):
                length = max(2,round(rng.integers(14,43)*scale))
                width = max(1,round(rng.uniform(1.1,2.6)*scale))
                opacity = int(rng.integers(145,256))
                cv2.line(streaks,(int(x),int(y)),(int(x)-length//4,int(y)+length),opacity,width,cv2.LINE_AA)
        # Display only: a 1 px streak of an 8 ms exposure vanishes in a UI tile, so widen and soften the
        # rendered particle streaks. The proof keeps the unmodified per-particle buffers above.
        shown = cv2.dilate(streaks,np.ones((1,max(2,round(2*w/1600))),np.uint8))
        shown = cv2.GaussianBlur(shown,(0,0),.7*w/1600+.3)
        alpha = shown[:,:,None].astype(np.float32)*(.35+.4*strength)/255.
        rgb = rgb*(1-alpha)+210*alpha
    return np.clip(np.rint(rgb),0,255).astype(np.uint8)
