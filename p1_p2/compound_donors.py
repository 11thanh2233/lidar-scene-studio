"""Rigid motorcycle-and-cargo assemblies built from audited source GLBs."""
from copy import deepcopy
import hashlib
import json

import numpy as np

from av2_rays import triangle_ranges
from phase2c_asset import require


CLASS = "motorcycle_cargo"
# Keep the cargo dimensions within the width and length of a rear carrier.
RECIPES = {
    "Motorcycle_Chenchanchong_Cardboard_Box": ("Motorcycle_Chenchanchong", "Cardboard_Box", .9),
    "Classic_Motorbike_Closed_Carton_Box": ("Classic_Motorbike", "Closed_Carton_Box", .65),
    "Classic_Motorcycle_Wood_Box": ("Classic_Motorcycle", "Wood_Box", .44),
}


def cargo_mount(bike, cargo, scale):
    length,width = cargo.size[:2]*scale
    require(length<=.48 and width<=.46,"CARGO_OUTSIDE_REAR_CARRIER_ENVELOPE")
    surfaces = [(part["v"],part["f"]) for part in bike.parts]
    top = bike.size[2]+.1
    offsets = np.array([(x,y) for x in (-.3,0,.3) for y in (-.3,0,.3)]) * [length,width]
    for x in np.linspace(-.32,-.10,10)*bike.size[0]:
        xy = offsets+[x,0.]
        origins = np.c_[xy,np.full(len(xy),top)]
        direction = np.tile([0.,0.,-1.],(len(xy),1))
        hits = np.full(len(xy),np.inf)
        for vertices,faces in surfaces:
            triangles = vertices[faces,:2]
            inside = ((triangles.max(axis=1)>=xy.min(axis=0)) &
                      (triangles.min(axis=1)<=xy.max(axis=0))).all(axis=1)
            if inside.any():
                hits = np.minimum(hits,triangle_ranges(origins,direction,vertices,faces[inside]))
        surface = top-hits
        height = surface.max()
        if .48<=height<=1.02 and np.count_nonzero(surface>=height-.05)>=3:
            # The mount touches the rear surface within the rendering tolerance.
            return np.array([x,0.,height-.005])
    raise ValueError("CARGO_REAR_CONTACT_NOT_VERIFIED")


def offset_texture_refs(value, offset):
    if isinstance(value,dict):
        for key,item in value.items():
            if key.endswith("Texture") and isinstance(item,dict) and "index" in item:
                item["index"] += offset
            offset_texture_refs(item,offset)


class MotorcycleCargo:
    def __init__(self, name, bike, cargo, scale):
        self.name, self.source, self.uniform_scale = name,bike.source,1.
        mount = cargo_mount(bike,cargo,scale)
        self.sources = [dict(asset=bike.name,sha256=bike.sha256,path=str(bike.source)),
                        dict(asset=cargo.name,sha256=cargo.sha256,path=str(cargo.source),
                             mount_m=mount.tolist(),scale=scale)]
        identity = [(row["sha256"],row.get("mount_m"),row.get("scale")) for row in self.sources]
        self.sha256 = hashlib.sha256(json.dumps(identity).encode()).hexdigest()

        self.parts = []
        self.materials = []
        self.textures = []
        for asset, factor, translation in ((bike,1.,np.zeros(3)),(cargo,scale,mount)):
            materials = deepcopy(asset.materials)
            for material in materials:
                offset_texture_refs(material,len(self.textures))
            offset = len(self.materials)
            self.materials.extend(materials)
            self.textures.extend(asset.sample_image({"index":i}) for i in range(len(asset.doc.get("textures",[]))))
            for part in asset.parts:
                self.parts.append({key:value for key,value in part.items() if not key.startswith("_")}
                                  | dict(v=part["v"]*factor+translation,mat=part["mat"]+offset))

        vertices = np.concatenate([p["v"][np.unique(p["f"])] for p in self.parts])
        lo,hi = vertices.min(axis=0),vertices.max(axis=0)
        origin = (lo+hi)/2
        origin[2] = lo[2]
        self.size = hi-lo
        self.used_vertices = vertices-origin
        for part in self.parts:
            part["v"] -= origin
        self.contacts = {name:(point-origin,tread-origin) for name,(point,tread) in bike.contacts.items()}

    def sample_image(self, ref):
        return self.textures[ref["index"]] if ref else None
