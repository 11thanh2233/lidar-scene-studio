"""AV2 camera QC using the Studio renderer and unchanged camera thresholds."""
import hashlib
import io
from functools import lru_cache
from threading import Lock

import cv2
import numpy as np
from PIL import Image

from av2_adapter import NS, RAY_UNVERIFIED, project
from mesh_weather import weather_rgb
from rain_audit import audit_camera, distribution
from sensor_proof import rain_field


def frame_state(log, sweep, seed, rate):
    cloud, acquisition = log.lidar(sweep)
    lidar = dict(timestamp=sweep, timestamp_hz=NS, world=log.pose(sweep))
    weather = dict(model="rain", rate=rate, wet=0., spray=0.)
    rain = rain_field(lidar, str(sweep), log.path.name, weather, seed)
    token = hashlib.sha256(("av2:"+rain["field_id"]).encode()).hexdigest()
    # No synthetic LiDAR writes until AV2 physical ray provenance is verified.
    snap = dict(info=dict(token=token), rain=rain, rain_hits={}, cloud=cloud,
                rain_before_returns=cloud, ids=np.zeros(len(cloud),np.uint8),
                rain_ray_input=(cloud,np.arange(len(cloud),dtype=np.int64)),
                sensors=(lidar,{}))
    return snap, weather, acquisition


def encode(arrays):
    with io.BytesIO() as stream:
        np.savez(stream, **arrays)
        return stream.getvalue()


def render_camera(log, snap, weather, sweep, channel, seed, *, ground=None, camera=None):
    camera = log.camera(channel,sweep) if camera is None else camera
    snap["sensors"][1][channel] = camera
    with Image.open(camera["path"]) as image:
        original = np.asarray(image.convert("RGB"))
    buffers = {}
    rgb = weather_rgb(original,camera,snap["cloud"],None,weather,seed,ground=ground,
                      rain=snap["rain"],camera_sensor=camera,proof=buffers)
    buffers["binding"] = np.array([snap["info"]["token"],snap["rain"]["field_id"],
                                 channel,str(camera["timestamp"])])
    return camera, original, rgb, buffers


def camera_qc(snap, camera, buffers, control="correct", *, include_rows=False):
    result = audit_camera(None,camera["name"],snap,control,native_buffer=encode(buffers))
    rows = result.pop("rows",[])
    common = [row for row in rows if row.get("anchor_observed") and row.get("expected_uv") is not None]
    expected = np.asarray([r["expected_uv"] for r in common]).reshape(-1,2)
    observed = np.asarray([r["observed_uv"] for r in common]).reshape(-1,2)
    inv_k = np.linalg.inv(camera["K"])
    a = np.column_stack((expected,np.ones(len(common)))) @ inv_k.T
    b = np.column_stack((observed,np.ones(len(common)))) @ inv_k.T
    angular = np.arctan2(np.linalg.norm(np.cross(a,b),axis=1),np.sum(a*b,axis=1))*1000
    result.pop("calibration",None)
    result["angular_mrad"] = distribution(angular)
    result["lidar_geometry"] = "NOT_VERIFIED"
    result["cross_sensor_status"] = "NOT_VERIFIED"
    result["ray_geometry_reason"] = RAY_UNVERIFIED
    if include_rows:
        result["rows"] = [r for r in rows if r["visible_pixels"]][:256]
    return result


def overlay(original, cloud, camera, boxes=(), *, show_points=True, box_color=(255,180,60)):
    image = original.copy()
    height,width = image.shape[:2]
    if show_points:
        uv,z,mask = project(cloud[:,:3],camera)
        pts = np.flatnonzero(mask)
        pts = pts[np.argsort(z[pts])[::-1]]
        for i in pts[::3]:
            x,y = np.rint(uv[i]).astype(int)
            if 0<=x<width and 0<=y<height:
                depth = min(100,int(z[i]))
                cv2.circle(image,(x,y),2,(25+2*depth,240-depth,235-depth),-1)
    signs = np.array([[x,y,z] for x in (-1,1) for y in (-1,1) for z in (-1,1)])
    for box in boxes:
        local = signs*np.asarray(box["dimensions_m"])/2
        pose = box["ego_from_box"]
        corners = local@pose[:3,:3].T+pose[:3,3]
        px,d,_ = project(corners,camera)
        for i in range(8):
            for bit in (1,2,4):
                j=i^bit
                if i<j and min(d[i],d[j])>.3:
                    ok,a,b=cv2.clipLine((0,0,width,height),tuple(np.rint(px[i]).astype(int)),tuple(np.rint(px[j]).astype(int)))
                    if ok:
                        cv2.line(image,a,b,box_color,2)
    return image


def jpeg(rgb):
    with io.BytesIO() as stream:
        Image.fromarray(rgb).save(stream,format="JPEG",quality=88)
        return stream.getvalue()


class Av2Review:
    """Bounded read-only preview isolated from P1 insertion and CVAT exports."""
    def __init__(self,dataset):
        self.dataset = dataset
        self.lock = Lock()

    def manifest(self):
        return [{"log":name,"sweeps":[str(x) for x in log.sweeps],"cameras":list(log.images)}
                for name in self.dataset.logs for log in (self.dataset.log(name),)]

    @lru_cache(maxsize=2)
    def preview(self,name,sweep,channel,seed,rate):
        if not 0<=seed<=999999 or not 5<=rate<=150:
            raise ValueError("Invalid AV2 preview seed or rain intensity")
        log=self.dataset.log(name)
        snap,weather,_=frame_state(log,sweep,seed,rate)
        camera,original,rgb,buffers=render_camera(log,snap,weather,sweep,channel,seed)
        boxes = log.boxes.get(sweep,[])
        sample = snap["cloud"][::max(1,len(snap["cloud"])//12000),:3]
        ego = log.pose(sweep)
        polygons = [(poly-ego[:3,3]) @ ego[:3,:3] for poly in log.map_polygons()]
        data = dict(log=name,sweep_ns=str(sweep),camera_ns=str(camera["timestamp"]),
                    delta_ns=camera["delta_ns"],width=camera["width"],height=camera["height"],
                    points=sample.round(3),boxes=boxes,map=polygons,
                    qc=camera_qc(snap,camera,buffers,include_rows=True))
        return data, dict(original=camera["path"].read_bytes(),rain=jpeg(rgb),
                          projection=jpeg(overlay(original,snap["cloud"],camera,boxes)))
