"""Read and normalize the supplied, self-contained static glTF truck."""
import hashlib
import io
import json
import struct
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial.transform import Rotation


COMPONENTS = {5121: "u1", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
WIDTHS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3}
PROJECT_AXES = np.array([[1., 0., 0.], [0., 0., 1.], [0., -1., 0.]])


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def node_matrix(node):
    if "matrix" in node:
        return np.asarray(node["matrix"], float).reshape(4, 4).T
    matrix = np.eye(4)
    matrix[:3, :3] = (Rotation.from_quat(node.get("rotation", [0, 0, 0, 1])).as_matrix()
                      * node.get("scale", [1, 1, 1]))
    matrix[:3, 3] = node.get("translation", [0, 0, 0])
    return matrix


class TruckAsset:
    def __init__(self, path, clearance_variant=False):
        self.path = Path(path)
        data = self.path.read_bytes()
        self.sha256 = hashlib.sha256(data).hexdigest()
        magic, version, size = struct.unpack_from("<4sII", data)
        require(magic == b"glTF" and version == 2 and size == len(data), "INVALID_GLB_HEADER")
        chunks = {}
        offset = 12
        while offset < size:
            length, kind = struct.unpack_from("<I4s", data, offset)
            offset += 8
            chunks[kind] = memoryview(data)[offset:offset+length]
            offset += length
        require(offset == size, "INVALID_GLB_CHUNKS")
        self.doc = json.loads(bytes(chunks[b"JSON"]))
        self.binary = chunks[b"BIN\x00"]
        require(not self.doc.get("extensionsRequired") and not self.doc.get("skins")
                and not self.doc.get("animations") and len(self.doc["buffers"]) == 1, "UNSUPPORTED_GLB")
        self.materials = self.doc["materials"]
        self.textures = []
        for entry in self.doc["images"]:
            view = self.doc["bufferViews"][entry["bufferView"]]
            offset = view.get("byteOffset", 0)
            with Image.open(io.BytesIO(self.binary[offset:offset+view["byteLength"]])) as image:
                self.textures.append(np.asarray(image.convert("RGBA")))
        self.parts = []
        for root in self.doc["scenes"][self.doc["scene"]]["nodes"]:
            self.read_node(root, np.eye(4))
        self.contacts = {}
        for part in self.parts:
            vertices = part["v"]
            if part["name"].startswith("Wheel, ") and self.materials[part["mat"]]["name"] == "Tyres":
                bottom = vertices[:, 2].min()
                tread = vertices[np.abs(vertices[:, 2]-bottom) <= .0001]
                require(len(tread) >= 2, "TYRE_CONTACT_GEOMETRY_MISSING")
                point = (tread.min(axis=0)+tread.max(axis=0))/2
                point[2] = bottom
                self.contacts[part["name"].split(" - ")[0]] = (point, tread)
        require(len(self.contacts) == 6, "EXPECTED_SIX_TYRES")
        raw = np.concatenate([part["v"][np.unique(part["f"])] for part in self.parts])
        self.raw_bounds = np.stack([raw.min(axis=0), raw.max(axis=0)])
        ground_z = min(point[2] for point, _ in self.contacts.values())
        self.clearance_variant = clearance_variant
        self.source_triangles = sum(len(p["f"]) for p in self.parts)
        self.clearance_problem = self.inspect_clearance(ground_z, clearance_variant)
        self.origin = np.r_[raw[:, :2].mean(axis=0), ground_z]
        self.origin[:2] = self.raw_bounds[:, :2].mean(axis=0)
        active = np.concatenate([part["v"][np.unique(part["f"])] for part in self.parts])
        self.size = np.ptp(active, axis=0)
        require(np.max(np.abs(np.ptp(raw, axis=0) - [7.244, 2.648, 3.450])) < .01,
                "NOMINAL_DIMENSIONS_MISMATCH")
        if clearance_variant:
            require(abs(active[:, 2].min()-ground_z) < .001, "NON_TYRE_GEOMETRY_BELOW_GROUND")
        self.degenerate = 0
        for part in self.parts:
            part["v"] -= self.origin
            tri = part["v"][part["f"]]
            normal = np.cross(tri[:, 1]-tri[:, 0], tri[:, 2]-tri[:, 0])
            keep = np.linalg.norm(normal, axis=1) > 1e-11
            self.degenerate += int((~keep).sum())
            part["f"] = part["f"][keep]
        self.used_vertices = np.unique(np.concatenate([p["v"][np.unique(p["f"])] for p in self.parts]), axis=0)
        self.contacts = {name: (point-self.origin, tread-self.origin)
                         for name, (point, tread) in self.contacts.items()}
        require(np.ptp([point[2] for point, _ in self.contacts.values()]) < .001, "TYRES_NOT_COPLANAR")

    def inspect_clearance(self, ground_z, remove):
        findings = []
        for part in self.parts:
            faces = part["f"]
            if part["v"][faces, 2].min() >= ground_z-.001:
                continue
            welded, reverse = np.unique(np.round(part["v"], 5), axis=0, return_inverse=True)
            tri = reverse[faces]
            graph = coo_matrix((np.ones(tri.size), (tri.ravel(), tri[:, [1, 2, 0]].ravel())),
                               shape=(len(welded), len(welded)))
            _, labels = connected_components(graph, directed=False)
            for component in np.unique(labels[welded[:, 2]<ground_z-.001]):
                hits = labels[tri[:, 0]] == component
                points = part["v"][np.unique(faces[hits])]
                findings.append(dict(node=part["name"], triangles=int(hits.sum()),
                                     bounds_m=[points.min(axis=0).tolist(), points.max(axis=0).tolist()],
                                     below_tread_m=float(ground_z-points[:, 2].min())))
                if remove:
                    require(self.sha256 == "22fe3e7d96cd003154ad3345ecc281989d40d0d26fee2e485e07f82d08a4a7e4"
                            and part["name"] == "Chassis - Chassis, frame, axles and wells, black"
                            and int(hits.sum()) == 112, "UNRECOGNIZED_CLEARANCE_COMPONENT")
                    part["f"] = faces[~hits]
        return findings

    def accessor(self, index):
        acc = self.doc["accessors"][index]
        view = self.doc["bufferViews"][acc["bufferView"]]
        require(view.get("buffer", 0) == 0 and not acc.get("sparse") and not acc.get("normalized"),
                "UNSUPPORTED_ACCESSOR_LAYOUT")
        dtype = np.dtype(COMPONENTS[acc["componentType"]])
        width = WIDTHS[acc["type"]]
        start = view.get("byteOffset", 0)+acc.get("byteOffset", 0)
        stride = view.get("byteStride", width*dtype.itemsize)
        end = start+(acc["count"]-1)*stride+width*dtype.itemsize
        require(end <= view.get("byteOffset", 0)+view["byteLength"], "ACCESSOR_OUTSIDE_BUFFER_VIEW")
        return np.ndarray((acc["count"], width), dtype, self.binary, start, (stride, dtype.itemsize))

    def read_node(self, index, parent):
        node = self.doc["nodes"][index]
        matrix = parent @ node_matrix(node)
        if "mesh" in node:
            linear = matrix[:3, :3]
            for primitive in self.doc["meshes"][node["mesh"]]["primitives"]:
                require(primitive.get("mode", 4) == 4 and "indices" in primitive, "EXPECTED_INDEXED_TRIANGLES")
                attrs = primitive["attributes"]
                vertices = (self.accessor(attrs["POSITION"]) @ linear.T + matrix[:3, 3]) @ PROJECT_AXES
                normal = self.accessor(attrs["NORMAL"]) @ np.linalg.inv(linear) @ PROJECT_AXES
                uv = self.accessor(attrs["TEXCOORD_0"])
                faces = self.accessor(primitive["indices"]).reshape(-1, 3).astype(np.int32)
                mat = self.materials[primitive["material"]]
                base = mat.get("pbrMetallicRoughness", {}).get("baseColorTexture", {})
                require("index" in base and not base.get("texCoord") and not base.get("extensions")
                        and mat.get("alphaMode", "OPAQUE") in ("OPAQUE", "BLEND"), "UNSUPPORTED_MATERIAL")
                require(np.isfinite(vertices).all() and np.isfinite(normal).all() and np.isfinite(uv).all()
                        and len(vertices) == len(uv) == len(normal) and faces.max() < len(vertices),
                        "INVALID_GEOMETRY_OR_UV")
                self.parts.append(dict(name=node["name"], v=vertices, n=normal, uv=uv, f=faces,
                                       mat=primitive["material"]))
        for child in node.get("children", []):
            self.read_node(child, matrix)

    def texture(self, material):
        props = self.materials[material]["pbrMetallicRoughness"]
        idx = props["baseColorTexture"]["index"]
        return self.textures[self.doc["textures"][idx]["source"]], np.array(props.get("baseColorFactor", [1]*4))

    def audit(self):
        return dict(input=str(self.path), sha256=self.sha256, asset=self.doc["asset"],
                    dimensions_m=self.size.tolist(), source_dimensions_m=np.ptp(self.raw_bounds, axis=0).tolist(),
                    axes_file_to_project=PROJECT_AXES.tolist(), clearance_variant=self.clearance_variant,
                    original_clearance_defects=self.clearance_problem,
                    translated_origin_in_project_axes_m=self.origin.tolist(),
                    bounds_after_axis_rotation_before_origin_shift_m=self.raw_bounds.tolist(),
                    nodes=len(self.doc["nodes"]), meshes=len(self.parts),
                    source_triangles=self.source_triangles,
                    render_triangles=sum(len(p["f"]) for p in self.parts),
                    degenerate_triangles_excluded=self.degenerate,
                    vertex_records=sum(len(p["v"]) for p in self.parts),
                    material_names=[m["name"] for m in self.materials],
                    texture_slots=len(self.doc["textures"]), image_shapes=[list(t.shape) for t in self.textures],
                    contacts={name: dict(xyz_m=xyz.tolist(), tread_vertices=len(tread))
                              for name, (xyz, tread) in self.contacts.items()})


if __name__ == "__main__":
    import sys
    print(json.dumps(TruckAsset(sys.argv[1]).audit(), indent=2))
