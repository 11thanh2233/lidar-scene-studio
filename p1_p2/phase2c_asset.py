"""Read-only glTF audit and explicit truck asset normalization for Phase 2C."""
import hashlib
import io
import json
from pathlib import Path
import re
import struct

import numpy as np
from PIL import Image
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from phase2b_asset import node_matrix, require


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "runs" / "phase2c"
GLB_LICENSE = "https://creativecommons.org/licenses/by/4.0/"
FRENCH_VAN_SCALE = 4.28 / 165.116
from pathlib import PureWindowsPath
import os
from collections import OrderedDict
import threading

# Decoded textures are 10 to 100 times their file size (an 8K map is 256 MB), so a model keeps only its file bytes and
# decodes a texture when a render samples it. The decoded arrays are shared here and the least recently used ones go
# first once the budget is passed.
TEXTURE_BUDGET = int(os.environ.get("P1P2_TEXTURE_CACHE_MB") or 2048) << 20
_textures, _textures_lock = OrderedDict(), threading.Lock()


def decoded_texture(key, data):
    with _textures_lock:
        if key in _textures:
            _textures.move_to_end(key)
            return _textures[key]
    with Image.open(io.BytesIO(data)) as img:   # outside the lock: two renders may decode different textures at once
        image = np.asarray(img.convert("RGBA"))
    with _textures_lock:
        _textures[key] = image
        while len(_textures)>1 and sum(t.nbytes for t in _textures.values())>TEXTURE_BUDGET:
            _textures.popitem(last=False)   # a render that still holds the array keeps it alive; the cache only forgets it
    return image


def asset_path(path):
    """Manifest ghi đường dẫn GLB theo máy tác giả (E:/BuildPhase/assets/<lớp>/...).
    Đổi sang thư mục assets/ ở gốc repo; biến môi trường P1P2_ASSETS (hoặc --assets của p1p2.py) trỏ sang chỗ khác."""
    root = os.environ.get("P1P2_ASSETS") or Path(__file__).resolve().parent.parent / "assets"
    parts = PureWindowsPath(path).parts
    return Path(root).joinpath(*parts[[p.lower() for p in parts].index("assets") + 1:])


# Forward axes and contact regions correspond to the unmodified source GLBs.
VEHICLE_PRESETS = {
    "Asia_Towner_Daihatsu_HiJet": ("bus",(-1,0,0),1.0,"Red Fox / nokillnando",
        "05af2473934e4bc68975fa89f842481c",None,None,"centered_corners"),
    "Mini_Bus_Hippe": ("bus",(0,0,-1),4.5/6.39167,"emelyarules",
        "30736c8fad4a46f792578084be3d72f8",None,None,"centered_corners"),
    "Classic_Motorbike": ("motorcycle",(0,0,-1),1.0,"DeclanLea14",
        "24158b63a5ed4e9f90b2b8f6b37dc399",None,None,"centered_axles"),
    "Classic_Motorcycle": ("motorcycle",(0,0,-1),1.0,"DeclanLea14",
        "f246ff1a68d3459892f9420b744a58b6",None,None,"parked_motorcycle"),
    "Motorcycle_Jelvehkar": ("motorcycle",(1,0,0),2.2/7.4271,"Jelvehkar",
        "a315eb26f85741a798f648dbcb526fb7",None,None,"centered_axles"),
    "LAZ_695": ("bus",(0,0,1),.01,"Alt",
        "ddfd0b9846c24a058874521e9d170bcb",None,None,"centered_corners"),
    "Van_Hool_A500_Algerian_Bus": ("bus",(-1,0,0),11.43/32.313,"Belmihoub",
        "102a5b1d5dae4a15b44484cba54f941b",None,None,"centered_corners"),
    "Concrete_Barrier_Neverfollow81": ("barrier",(0,0,1),1.0,"neverfollow81",
        "d3681275ccc54d0eb7f3904c9bd0a543",None,None,"base"),
    "Water_Barriers": ("barrier",(0,0,1),1.0,"xplanepilot",
        "b39c313f0b2148dca48bf113529fb06e",None,None,"base"),
    "No_Parking_Traffic_Cone": ("traffic_cone",(0,0,1),.001,"nahcoika",
        "ffc29b8ecfc44aeda0c7b8878813b860",None,None,"base"),
    "Traffic_Cone_Jamie_McFarlane": ("traffic_cone",(0,0,1),.35,"Jamie McFarlane",
        "66b282e65d3b4da8a883ae8579bfb33c",None,None,"base"),
    "2011_Lamborghini_Aventador_LB_Works": ("car",(0,0,1),4.78/.0491796855,"Ddiaz Design",
        "94a4c0fcd6e2456dbe6d4f10b872b828",None,None,"centered_corners"),
    "Ford_Escort_RS1600_1970": ("car",(0,0,-1),.001,"slowpoly",
        "6e95c7713c1c43b3b9b981d3ccfe5e32",None,None,"centered_corners"),
    "Subaru_Impreza_WRX_STi_GRFB": ("car",(0,0,-1),4.415/17.69589901,"Mona x Supercars",
        "f77bb455ad644776ac67dd4cf523c049",None,"Subarugrb0011Mtl","centered_corners"),
    "Dennis_Posed_004": ("pedestrian",(0,0,1),.01,"Renderpeople",
        "e211ffd52a96416e89c0cc415a388d61",None,None,"base"),
    "Fabienne_Percy_001": ("pedestrian",(0,0,1),.01,"Renderpeople",
        "8c9bfd4fb8a444b3a42a4fc31935a2fb",None,None,"base"),
    "Skylar_Breeze_Summer_Character": ("pedestrian",(0,0,1),1.0,"XRProfXR",
        "3d6c7bcbd19442f1a787ba4b3d75c2e5",None,None,"base"),
    "Woman_Walking_Arion_Digital": ("pedestrian",(0,0,1),.001,"Arion Digital",
        "7fdd3ab66966442db81cc8a7f4f741aa",None,None,"base"),
    "Casual_Teen_Portrait": ("pedestrian",(0,0,1),1.0,"restore50",
        "afe657a795914012a1a0d448d6f04ed9",None,None,"feet"),
    "Full_Body_Scan_Clean_Pose": ("pedestrian",(-1,0,0),.01,"OverseerThuror",
        "ae9559912f6240a8a87057911b69edd0",None,None,"feet"),
    "Jersey_Barrier": ("barrier",(0,0,1),1.0,"emran.bayati",
        "b52246c9611a42a99a03b425535a0237",None,None,"base"),
    "Road_Cone_Emil_Gilmutdinov": ("traffic_cone",(0,0,1),1.0,"Emil Gilmutdinov",
        "29245fb4354e492b8e6bcf88f202737a",None,None,"base"),
    "2014_Toyota_Corolla_E180_EU": ("car",(0,0,1),4.62/4.343,"Armored Wave",
        "36f95efb0585464cae43a25a3b3392e8","corolla_e180_wheels",None,"corners"),
    "BMW_E46_1998": ("car",(0,0,-1),4.478/288.74200439,"slowpoly",
        "ecc42a37c7e2409b9fd05665512843ce",None,None,"corners"),
    "Honda_Civic_Hatchback": ("car",(0,0,1),4.5466/181.44639245,"Nieve5677",
        "15ae9464a58a4e4a8245b4c39f103ece",None,None,"centered_corners"),
    "Proyecto_Bus_Pisilla": ("bus",(0,0,1),1.0,"u project",
        "8a13596153504f92a1b39320c70860c4",None,None,"centered_corners"),
    "Rusty_Bicycle": ("bicycle",(0,0,-1),1.75/8.43674612,'Piotr "Pjot" Dyderski',
        "08d23d386ea54399bf56e5f01a392674",None,None,"centered_axles"),
    "Mini_Bicycle": ("bicycle",(0,0,-1),1.0,"Absolute Pen",
        "056e8466659f4df5888d4b92d6891e67",None,None,"centered_axles"),
    "Vintage_Bicycle_Onur": ("bicycle",(0,0,-1),1.0,"Onur",
        "973be19e62d94d308b668679d9abacf0",None,None,"centered_axles"),
    "Motorcycle_Chenchanchong": ("motorcycle",(1,0,0),1.0,"Chenchanchong",
        "d3077af5fcf8464c884c6c1d611ff69b",None,None,"centered_axles"),
    "Motorcycle_Gdev_Swapon": ("motorcycle",(-1,0,0),1.0,"gdev.swapon",
        "3834fb8c1fc748f19439f9bfaf1d89f3",None,None,"centered_axles"),
    "Etalon_A079_Reworked": ("bus",(0,0,-1),3.8/4.532,"Randonavt",
        "a948b6756f634a939cca2a4ef5f71815","_wheel",None,"nodes"),
    "Old_Bicycle": ("bicycle",(1,0,0),1.10/9.94,"Tidominer",
        "17ab00cb733443a2b552a2b620a68087","Tire-Pattern","Bicycle-Tire","nodes"),
    "Ducati_Super_Sports": ("motorcycle",(0,0,1),1.0,"Noah",
        "ee644039cc634ae88be57e68a83c4aeb",None,"tire_sw.001","axles"),
    "Hyundai_HL975A_Wheel_Loader": ("construction_vehicle",(0,0,1),1.0,"Lassi Kaukonen",
        "3ae998672f994c6f9ce2f336c88c8cac",None,None,"loader"),
    "JCB_Loader_2K": ("construction_vehicle",(-1,0,0),2.5665,"rollthebryce",
        "7c1b41c38b3747aeb3d12298aec42376",None,"TireRubber","corners"),
    "Forklift_Loader_Special_Equipment": ("construction_vehicle",(0,0,1),1.0,"arpoint",
        "4b649a22107d42dfbe2eea82e80182e3","/Wheel_rear","Material_39","centered_corners"),
    "Lowpoly_Rusty_Car_Trailer_Game_Ready": ("trailer",(0,0,1),2.0/12.317,"Rashad Ibrahimli",
        "076c42db114b40f191a2119f3c67f3fe",None,None,"trailer"),
    "Trailer_Svartfilin": ("trailer",(1,0,0),1.0,"svartfilin",
        "5a53a60a27144183ab825f559ed73a80",None,None,"centered_trailer"),
}
ASSETS = {
    "1984_Suzuki_Kei_Truck": {
        "axis": [0, 0, -1], "class": "truck",
        "tire_material_prefix": "TireRing171Mtl.",
        "download_credit": (
            "https://skfb.ly/puqyA", "untitled.vvti", "Hubcap1235",
            "https://sketchfab.com/3d-models/1984-suzuki-kei-truck-c08fd6d5410b4a4099043033907616bd",
        ),
    },
    "LCT_3000": {"axis": [1, 0, 0], "class": "truck", "source_verified": True},
    "French_Delivery_Van": {
        "axis": [-1, 0, 0], "class": "truck", "scale": FRENCH_VAN_SCALE,
        "tire_material": "tire",
        "download_credit": (
            "https://skfb.ly/pupBL", "Daniel Zhabotinsky", "Daniel Zhabotinsky",
            "https://sketchfab.com/3d-models/french-delivery-van-low-poly-model-a350a422d200485ea57778dc42139edc",
        ),
    },
    "Civilian_Truck": {"axis": [0, 0, 1], "class": "truck"},
    "Truck_Old_One": {"axis": [0, 0, -1], "class": "truck", "source_verified": True},
    "Fuel_Truck": {"axis": [0, 0, 1], "class": "truck+trailer", "source_verified": True},
    "Fire_Truck": {"axis": [0, 0, 1], "class": None},
    "Rusty_Truck": {"axis": None, "class": "truck"},
}
for name,(label,axis,scale,author,uid,node,material,method) in VEHICLE_PRESETS.items():
    ASSETS[name] = dict(axis=axis,scale=scale,**{"class":label},vehicle_credit=(author,uid),
                       contact_node=node,contact_material=material,contact_method=method)
DTYPES = {5121: "u1", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
WIDTH = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}
SUPPORTED = {"KHR_materials_pbrSpecularGlossiness", "KHR_texture_transform",
             "KHR_materials_clearcoat", "KHR_materials_emissive_strength", "KHR_materials_specular",
             "KHR_materials_unlit"}


class Candidate:
    allow_rest_skin = False

    def __init__(self, path):
        self.source = path
        self.name = path.parent.name
        self.policy = ASSETS[self.name]
        raw = path.read_bytes()
        self.bytes = len(raw)
        self.sha256 = hashlib.sha256(raw).hexdigest()
        license_bytes = (path.parent/"LICENSE.txt").read_bytes()
        self.license = license_bytes.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n").strip()
        self.license_sha256 = hashlib.sha256(license_bytes).hexdigest()
        self.parts = []
        self.contacts = {}
        self.read_glb(raw)
        self.verify_license()
        self.materials = self.doc["materials"]
        self.read_images()
        for index in self.doc["scenes"][self.doc.get("scene", 0)]["nodes"]:
            self.read_node(index, np.eye(4), ())
        require(self.parts, "GLB_WITHOUT_PRIMITIVES")
        self.triangles = sum(len(p["f"]) for p in self.parts)
        # Map native forward to x, native glTF up to z, and maintain handedness.
        forward = np.asarray(self.policy["axis"], float) if self.policy["axis"] else self.axle_heading()
        forward /= np.linalg.norm(forward)
        up = np.array([0, 1, 0])
        self.axes = np.column_stack([forward, np.cross(up, forward), up])
        self.prepare_geometry()

    def axle_heading(self):
        axles = {}
        for axis in ("FRONT", "BACK"):
            wheel_centers = []
            for side in ("L", "R"):
                matches = [p for p in self.parts if f"/RTRUCK_WHEEL_{axis}_{side}_" in p["name"]]
                require(len(matches)==1, "EXPECTED_SEPARATE_RUSTY_WHEELS")
                vertices = matches[0]["v"]
                wheel_centers.append((vertices.min(axis=0)+vertices.max(axis=0))/2)
            axles[axis] = np.mean(wheel_centers, axis=0)
        delta = axles["FRONT"]-axles["BACK"]
        delta[1] = 0.
        return delta

    def read_glb(self, raw):
        require(len(raw)>=20 and struct.unpack_from("<4sII", raw)==(b"glTF", 2, len(raw)), "INVALID_GLB_HEADER")
        chunks = {}
        offset = 12
        while offset+8 <= len(raw):
            size, tag = struct.unpack_from("<I4s", raw, offset)
            offset += 8
            require(offset+size<=len(raw) and size%4==0 and tag not in chunks, "INVALID_GLB_CHUNK")
            chunks[tag] = memoryview(raw)[offset:offset+size]
            offset += size
        require(offset==len(raw) and set(chunks)=={b"JSON", b"BIN\x00"}, "INVALID_GLB_LAYOUT")
        self.doc = json.loads(bytes(chunks[b"JSON"]))
        self.buffer = chunks[b"BIN\x00"]
        require(self.doc["asset"]["version"]=="2.0" and len(self.doc["buffers"])==1
                and not self.doc["buffers"][0].get("uri")
                and (self.allow_rest_skin or not (self.doc.get("skins") or self.doc.get("animations"))), "EXPECTED_STATIC_EMBEDDED_GLTF")
        require(set(self.doc.get("extensionsRequired", []))<=SUPPORTED, "UNSUPPORTED_REQUIRED_EXTENSION")
        for view in self.doc["bufferViews"]:
            end = view.get("byteOffset", 0)+view["byteLength"]
            require(view["buffer"]==0 and end<=len(self.buffer), "INVALID_BUFFER_VIEW")

    def verify_license(self):
        self.provenance = self.doc["asset"].get("extras", {})
        author = self.provenance.get("author", "").split(" (")[0]
        declared_author = re.search(r"^Author:\s*(.+)$", self.license, re.MULTILINE)
        declared_source = re.search(r"^Source:\s*(https://\S+)", self.license, re.MULTILINE)
        source_url = declared_source[1] if declared_source else None
        valid_credit = bool(declared_author and declared_author[1]==author and source_url
                            and "CC BY 4.0" in self.license)
        if "download_credit" in self.policy:
            short_url, credit_name, glb_author, canonical = self.policy["download_credit"]
            valid_credit = (f"({short_url}) by {credit_name} is licensed under Creative Commons Attribution" in self.license
                            and author == glb_author and self.provenance.get("source") == canonical)
            source_url = short_url
        if "vehicle_credit" in self.policy:
            credit_name,uid = self.policy["vehicle_credit"]
            source_url = self.provenance.get("source","")
            valid_credit = (author==credit_name and source_url.endswith("-"+uid)
                            and f"by {credit_name} is licensed under Creative Commons Attribution" in self.license)
        require(valid_credit and GLB_LICENSE in self.license.replace("http://","https://") and
                "CC-BY-4.0" in self.provenance.get("license", "") and
                self.provenance.get("source", "").startswith("https://sketchfab.com/3d-models/"),
                "CC_BY_OR_PROVENANCE_MISMATCH")
        self.provenance = dict(self.provenance, author_display=author, declared_source=source_url,
                               license_url=GLB_LICENSE, source_page_confirmed=self.policy.get("source_verified", False))
        if "download_credit" in self.policy:
            self.provenance["download_author_display"] = credit_name

    def accessor(self, idx):
        acc = self.doc["accessors"][idx]
        view = self.doc["bufferViews"][acc["bufferView"]]
        dtype = np.dtype(DTYPES[acc["componentType"]])
        width = WIDTH[acc["type"]]
        stride = view.get("byteStride", dtype.itemsize*width)
        offset = acc.get("byteOffset", 0)
        require(not acc.get("sparse") and not acc.get("normalized") and acc["count"]>0 and
                stride>=dtype.itemsize*width and offset+(acc["count"]-1)*stride+dtype.itemsize*width<=view["byteLength"],
                "INVALID_ACCESSOR")
        start = view.get("byteOffset", 0)+offset
        return np.ndarray((acc["count"], width), dtype, self.buffer, start, (stride, dtype.itemsize))

    def image_bytes(self, index):
        view = self.doc["bufferViews"][self.doc["images"][index]["bufferView"]]
        offset = view.get("byteOffset", 0)
        return self.buffer[offset:offset+view["byteLength"]]

    def read_images(self):
        """Audit every embedded image from its header. Pixels are decoded on demand: see sample_image."""
        self.image_audit = []
        for index, meta in enumerate(self.doc.get("images", [])):
            data = self.image_bytes(index)
            with Image.open(io.BytesIO(data)) as img:
                require(img.format in ("PNG", "JPEG") and
                        img.format=={"image/png":"PNG", "image/jpeg":"JPEG"}[meta["mimeType"]], "TEXTURE_FORMAT_MISMATCH")
                self.image_audit.append(dict(width=img.width, height=img.height, mime=meta["mimeType"],
                                             sha256=hashlib.sha256(data).hexdigest()))

    def read_node(self, index, parent, names):
        node = self.doc["nodes"][index]
        matrix = parent @ node_matrix(node)
        names = (*names, node.get("name", str(index)))
        if "mesh" in node:
            linear = matrix[:3, :3]
            for primitive in self.doc["meshes"][node["mesh"]]["primitives"]:
                self.read_primitive(primitive, matrix, linear, names, node)
        for child in node.get("children", []):
            self.read_node(child, matrix, names)

    def vertex_geometry(self, attrs, matrix, linear, node):
        return (self.accessor(attrs["POSITION"]) @ linear.T+matrix[:3, 3],
                self.accessor(attrs["NORMAL"]) @ np.linalg.inv(linear))

    def read_primitive(self, primitive, matrix, linear, names, node):
        require(primitive.get("mode", 4)==4 and "indices" in primitive, "EXPECTED_TRIANGLES")
        a = primitive["attributes"]
        v, normal = self.vertex_geometry(a, matrix, linear, node)
        uv = [self.accessor(a[f"TEXCOORD_{i}"]) if f"TEXCOORD_{i}" in a else np.zeros((len(v), 2), np.float32)
              for i in range(4)]
        idx = self.accessor(primitive["indices"])
        require(idx.size%3==0 and np.issubdtype(idx.dtype, np.unsignedinteger)
                and int(idx.max())<len(v), "INVALID_TRIANGLE_INDICES")
        f = idx.reshape(-1, 3).astype(np.int32)
        mirrored = np.linalg.det(linear)<0
        if mirrored:
            f = f[:, [0, 2, 1]]
        if "TANGENT" in a:
            t = self.accessor(a["TANGENT"])
            tangent = np.c_[t[:, :3] @ linear.T, t[:, 3]*(-1 if mirrored else 1)]
        else:
            tangent = np.zeros((len(v), 4))
        material = primitive["material"]
        require(material<len(self.materials) and np.isfinite(v).all() and np.isfinite(normal).all()
                and np.isfinite(tangent).all() and all(len(u)==len(v) and np.isfinite(u).all() for u in uv),
                "NONFINITE_OR_INCONSISTENT_VERTEX_ATTRIBUTES")
        self.parts.append(dict(name="/".join(names), v=v, n=normal, uv=uv[0],
                               extra_uv=np.concatenate(uv[1:], axis=1), tangent=tangent, f=f, mat=material))

    def prepare_geometry(self):
        self.rejected = []
        self.uniform_scale = self.policy.get("scale",1.)
        for p in self.parts:
            p["v"] = (p["v"] @ self.axes) * self.uniform_scale
            p["n"] = p["n"] @ self.axes
            p["tangent"][:, :3] = p["tangent"][:, :3] @ self.axes
        self.native_lo, self.native_hi = self.bounds()
        self.native_size = self.native_hi-self.native_lo
        self.degenerate = 0
        kept = []
        for p in self.parts:
            v = p["v"][p["f"]]
            q = np.cross(v[:, 1]-v[:, 0], v[:, 2]-v[:, 0])
            good = np.linalg.norm(q, axis=1) > 1e-12*np.max(self.native_size)**2
            self.degenerate += int((~good).sum())
            p["f"] = p["f"][good]
            if len(p["f"]):
                kept.append(p)
        self.parts = kept
        self.size = self.native_size.copy()
        floor_limit = self.native_lo[2]+min(.025,.02*self.size[2])
        floor_area = 0.
        for part in self.parts:
            tri = part["v"][part["f"]]
            floor = tri[tri[:,:,2].max(axis=1)<=floor_limit]
            planar_area = np.cross(floor[:,1]-floor[:,0],floor[:,2]-floor[:,0])[:,2]
            floor_area += .5*np.abs(planar_area).sum()
        self.floor_area_ratio = floor_area/(self.size[0]*self.size[1])
        if self.floor_area_ratio>.25 and self.policy.get("contact_method") not in ("base","feet"):
            self.rejected.append("GROUND_LIKE_GEOMETRY_ATTACHED")
        if self.name=="Fire_Truck":
            self.rejected.extend(["FIRE_APPARATUS_NOT_IN_ACTIVE_NUSCENES_TAXONOMY", "METRIC_SCALE_UNVERIFIED"])
        if self.name=="Fuel_Truck":
            self.rejected.append("TRACTOR_TRAILER_ASSEMBLY_REQUIRES_TWO_LABELS")
        self.find_contact_regions()
        self.origin = (self.native_lo+self.native_hi)/2
        self.origin[2] = self.native_lo[2]
        for p in self.parts:
            p["v"] -= self.origin
        self.contacts = {k: (v-self.origin, t-self.origin) for k,(v,t) in self.contacts.items()}
        self.refresh_vertices()

    def bounds(self):
        used = [part["v"][np.unique(part["f"])] for part in self.parts]
        return np.min([v.min(axis=0) for v in used], axis=0), np.max([v.max(axis=0) for v in used], axis=0)

    def refresh_vertices(self):
        used = [part["v"][np.unique(part["f"])] for part in self.parts]
        self.used_vertices = np.concatenate(used)

    def find_contact_regions(self):
        parts = self.parts
        if "contact_method" in self.policy:
            node,material,method = (self.policy[k] for k in ("contact_node","contact_material","contact_method"))
            groups = [(p["name"],p["v"][np.unique(p["f"])]) for p in parts
                      if (node is None or node in p["name"])
                      and (material is None or self.materials[p["mat"]].get("name")==material)]
            require(groups,"MISSING_VEHICLE_CONTACT_GEOMETRY")
            if method!="nodes":
                vertices = np.vstack([v for _,v in groups])
                x,y,z = vertices.T
                if method=="loader":
                    # Work attachment extends past the front tyres.
                    mask = x<2.65
                else:
                    mask = np.ones(len(x),bool)
                if method in ("centered_corners","centered_axles","centered_trailer"):
                    x,y = vertices[:,:2].T-((self.native_lo+self.native_hi)/2)[:2,None]
                if method=="base":
                    groups = [("base",vertices)]
                elif method=="feet":
                    midline = (self.native_lo[1]+self.native_hi[1])/2
                    groups = [("left_sole",vertices[y>=midline]),
                              ("right_sole",vertices[y<midline])]
                elif method=="parked_motorcycle":
                    x = x-(self.native_lo[0]+self.native_hi[0])/2
                    wheel_limit = .20*self.size[0]
                    groups = [("rear_tire",vertices[x < -wheel_limit]),
                              ("kickstand",vertices[np.abs(x) <= wheel_limit]),
                              ("front_tire",vertices[x > wheel_limit])]
                elif method in ("trailer","centered_trailer"):
                    groups = [("jockey_support",vertices[(x>1.5)&(np.abs(y)<.15)])]
                    groups += [(f"wheel_{side}",vertices[(x<0)&(side*y>.45)]) for side in (-1,1)]
                else:
                    sides = (-1,1) if method in ("corners","centered_corners","loader") else (0,)
                    groups = [(f"axle_{axle}_side_{side}",vertices[mask&(axle*x>0)&((side*y>0) if side else mask)])
                              for axle in (-1,1) for side in sides]
            self.save_tire_contacts(groups)
            expected = {"nodes":6 if self.name=="Etalon_A079_Reworked" else 2,
                        "corners":4,"centered_corners":4,"axles":2,"centered_axles":2,
                        "loader":4,"trailer":3,"centered_trailer":3,"base":1,"feet":2,
                        "parked_motorcycle":3}[method]
            levels = [p[0][2] for p in self.contacts.values()]
            require(len(levels)==expected and np.ptp(levels)<=.04 and min(levels)-self.native_lo[2]<=.025,
                    "VEHICLE_CONTACTS_UNVERIFIED")
            return
        if self.name=="Fire_Truck":
            tire = [(p["name"],p["v"][np.unique(p["f"])]) for p in parts
                    if self.materials[p["mat"]].get("name")=="tire"]
            require(len(tire)==6,"FIRE_TIRE_SHELLS_UNVERIFIED")
            self.save_tire_contacts(tire)  # Audited in source units only.
            return
        if self.name=="Fuel_Truck":
            # Original wheel nodes on two tractor axles and two trailer axles.
            # Keep each actual tire, including duals. Placement applies the
            # existing tread/plane tolerance to the whole rigid assembly.
            wheel_nodes = {f"Circle.{i:03d}" for i in
                           (0,1,2,4,5,8,9,11,12,13,14,15,16,17)}
            groups = [(p["name"],p["v"][np.unique(p["f"])]) for p in parts
                      if p["name"].split("/")[-2] in wheel_nodes]
            require(len(groups)==len(wheel_nodes),"FUEL_WHEEL_NODES_UNVERIFIED")
            self.save_tire_contacts(groups)
            return
        names = {"LCT_3000": "WheelStock_", "Rusty_Truck": "RTRUCK_WHEEL_",
                 "Truck_Old_One": "PlateAndWheel_low.001/", "Civilian_Truck": None}
        tire_material = self.policy.get("tire_material_prefix")
        tire_exact = self.policy.get("tire_material")
        if self.name not in names and not tire_material and not tire_exact:
            return
        if tire_exact:
            groups = [(p["name"],p["v"][np.unique(p["f"])]) for p in parts
                      if self.materials[p["mat"]].get("name")==tire_exact]
        elif tire_material:
            groups = [(p["name"],p["v"][np.unique(p["f"])]) for p in parts
                      if self.materials[p["mat"]].get("name","").startswith(tire_material)]
        elif self.name=="Truck_Old_One":
            select = [p for p in parts if re.search(r"PlateAndWheel_low\.(001|016)/", p["name"])]
            groups = []
            for p in select:
                v = p["v"][np.unique(p["f"])]
                groups.extend((p["name"]+str(side), v[v[:,1]*side>0]) for side in (-1,1))
        elif names[self.name]:
            groups = [(p["name"], p["v"][np.unique(p["f"])]) for p in parts if names[self.name] in p["name"]]
        else:
            groups = self.infer_wheels(parts)
        self.save_tire_contacts(groups)
        self.tire_part_names = {key.rstrip("-1") if self.name=="Truck_Old_One" else key for key, _ in groups}
        if len(self.contacts)!=4:
            self.rejected.append("FOUR_TYRE_CONTACT_REGIONS_UNVERIFIED")
        else:
            levels = np.array([c[0][2] for c in self.contacts.values()])
            if np.ptp(levels)>.04:
                self.rejected.append("TYRE_CONTACT_LEVEL_RANGE_OVER_40_MM")
            if levels.min()-self.native_lo[2]>.025:
                self.rejected.append("GEOMETRY_BELOW_ALL_TYRE_CONTACTS")

    def save_tire_contacts(self, groups):
        for name, v in groups:
            if not len(v):
                continue
            bottom = v[:, 2].min()
            tread = np.unique(v[v[:, 2] <= bottom+.003], axis=0)
            point = tread.mean(axis=0)
            point[2] = bottom
            self.contacts[name] = (point, tread)

    def infer_wheels(self, parts):
        # Find disconnected shells after welding seams. Fallback to spatial
        # sections only when all four have tyre-shaped, near-floor shells.
        groups = []
        center = (self.native_lo+self.native_hi)*.5
        for part in parts:
            verts, inv = np.unique(np.round(part["v"], 4), axis=0, return_inverse=True)
            tri = inv[part["f"]]
            n, labels = connected_components(coo_matrix((np.ones(tri.size),
                                          (tri.ravel(), tri[:, [1, 2, 0]].ravel())),
                                          shape=(len(verts),len(verts))), directed=False)
            for component in np.unique(labels[verts[:, 2] < self.native_lo[2]+.075]):
                v = verts[labels==component]
                span = np.ptp(v, axis=0)
                dx, dy, dz = span
                if .38<dx<1.25 and .38<dz<1.25 and .10<dy<.65:
                    groups.append((f"{part['name']} shell {component}", v))
        by_corner = {}
        for name, v in groups:
            corner = tuple(v.mean(axis=0)[:2] > center[:2])
            if corner not in by_corner or (v[:,2].min(),-len(v)) < (
                    by_corner[corner][1][:,2].min(),-len(by_corner[corner][1])):
                by_corner[corner] = (name, v)
        return list(by_corner.values())

    def sample_image(self, ref):
        if not ref:
            return None
        idx = self.doc["textures"][ref["index"]]["source"]
        return decoded_texture((self.sha256, idx), self.image_bytes(idx))

    def diagnostic_lod(self):
        if self.triangles<250000:
            return None
        # Diagnostic preview only. No placement or LiDAR uses this reduction.
        step = max(self.size)/115
        num = 0
        for p in self.parts:
            _, idx, inv = np.unique(np.rint(p["v"]/step).astype(int), axis=0, return_index=True, return_inverse=True)
            face = inv[p["f"]]
            ordered = np.sort(face, axis=1)
            good = (ordered[:, 0]!=ordered[:, 1]) & (ordered[:, 1]!=ordered[:, 2])
            _, keep = np.unique(ordered[good], axis=0, return_index=True)
            p["f"] = face[good][np.sort(keep)]
            for key in ("v", "n", "uv", "extra_uv", "tangent"):
                p[key] = p[key][idx]
            num += len(p["f"])
        self.parts = [p for p in self.parts if len(p["f"])]
        return num

    def as_record(self):
        return dict(id=self.name, path=str(self.source), bytes=self.bytes, sha256=self.sha256,
                    license_sha256=self.license_sha256, provenance=self.provenance,
                    dimensions_native_m=self.native_size.tolist(), axes_file_to_project=self.axes.tolist(),
                    origin_offset_m=self.origin.tolist(), uniform_scale=self.uniform_scale,
                    triangles=self.triangles, degenerate_triangles=self.degenerate,
                    area_ratio_near_footprint_floor=self.floor_area_ratio,
                    materials=self.materials, images=self.image_audit, textures=len(self.doc.get("textures", [])),
                    extensions_used=self.doc.get("extensionsUsed", []), class_mapping=self.policy["class"],
                    contacts={name: dict(point_m=pos.tolist(), tread_samples=len(t))
                              for name, (pos,t) in self.contacts.items()}, reasons=self.rejected,
                    training_export_allowed=False)
