from functools import lru_cache
from pathlib import Path

import numpy as np

from phase2c_asset import ASSETS, Candidate, asset_path, node_matrix, require

SOURCES = {
    "buffalo": ("African_Buffalo", "african_buffalo.glb", (-.72, 0, .69), 77.,
                "planeta-elefante", "d85ea147be1f4eb891d254f6899ff4d6"),
    "cow": ("Cow_Josue_Boisvert", "cow.glb", (0, 0, 1), .085,
            "Josué Boisvert", "99d333e3b4e4470a8d7d38436489c001"),
}


class AnimalCandidate(Candidate):
    allow_rest_skin = True

    def texture(self, material):
        props = self.materials[material]["pbrMetallicRoughness"]
        return self.sample_image(props["baseColorTexture"]), np.array(props.get("baseColorFactor", [1.] * 4))

    def read_glb(self, raw):
        super().read_glb(raw)
        self.node_world = {}

        def visit(index, parent):
            node = self.doc["nodes"][index]
            matrix = parent @ node_matrix(node)
            self.node_world[index] = matrix
            for child in node.get("children", ()):
                visit(child, matrix)

        for root in self.doc["scenes"][self.doc.get("scene", 0)]["nodes"]:
            visit(root, np.eye(4))

    def vertex_geometry(self, attrs, matrix, linear, node):
        if "skin" not in node:
            return super().vertex_geometry(attrs, matrix, linear, node)
        skin = self.doc["skins"][node["skin"]]
        joints = self.accessor(attrs["JOINTS_0"])
        weights = self.accessor(attrs["WEIGHTS_0"])
        require(np.allclose(weights.sum(axis=1), 1., atol=.001), "INVALID_SKIN_WEIGHTS")
        inverse_bind = self.accessor(skin["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1)
        joint_world = np.stack([self.node_world[i] for i in skin["joints"]])
        blend = np.einsum("vi,vijk->vjk", weights, (joint_world @ inverse_bind)[joints])
        xyz = np.einsum("vij,vj->vi", blend[:, :3, :3], self.accessor(attrs["POSITION"])) + blend[:, :3, 3]
        normals = np.einsum("vi,vij->vj", self.accessor(attrs["NORMAL"]), np.linalg.inv(blend[:, :3, :3]))
        return xyz, normals


@lru_cache(maxsize=len(SOURCES))
def animal_asset(label):
    if label not in SOURCES:
        return None
    name, filename, axis, scale, credit, uid = SOURCES[label]
    path = Path(r"E:\BuildPhase") / "assets" / label / "candidates" / name / filename
    path = asset_path(str(path))
    if not path.is_file():
        raise FileNotFoundError(f"ANIMAL_DONOR_MISSING: {path}")
    ASSETS[name] = dict(axis=axis, scale=scale, vehicle_credit=(credit, uid),
                        contact_method="centered_corners", contact_node=None,
                        contact_material=None)
    return AnimalCandidate(path)


@lru_cache(maxsize=len(SOURCES))
def animal_geometry(label):
    asset = animal_asset(label)
    vertices, faces = [], []
    offset = 0
    for part in asset.parts:
        vertices.append(part["v"])
        faces.append(part["f"] + offset)
        offset += len(part["v"])
    return np.concatenate(vertices), np.concatenate(faces)
