from functools import lru_cache
from pathlib import Path

import numpy as np

from phase2c_asset import ASSETS, Candidate, asset_path, node_matrix, require

SOURCES = {
    "buffalo": ("African_Buffalo", "african_buffalo.glb", (-.72, 0, .69), 77.,
                "planeta-elefante", "d85ea147be1f4eb891d254f6899ff4d6"),
    "cow": ("Cow_Josue_Boisvert", "cow.glb", (0, 0, 1), .085,
            "Josué Boisvert", "99d333e3b4e4470a8d7d38436489c001"),
    # Scale = real size / native GLB size (length incl. head/tail). Optional 7th field: contact method,
    # "base" for objects that rest on their underside instead of four hooves.
    "dog": ("Dog_Dachshund", "Dog_Dachshund.glb", (0, 0, 1), .16,
            "PAndras", "046f4d21810e4bf68feabe393a6b83cf"),
    "deer": ("Male_Deer", "Male_Deer.glb", (0, 0, -1), 1.9,
             "iRahulRajput", "0793c1cf39464dd19fbda9a07c27902e"),
    "goat": ("Boer_Goat", "Boer_Goat.glb", (0, 0, 1), .63,
             "iRahulRajput", "d9a3eea388624b6cb6455ddee8866104"),
    "tire": ("Rust_Wheel", "Rust_Wheel.glb", (1, 0, 0), .8,
             "onlymorozov", "355bc1bceb1e46d5a0b80585da1ea084", "base"),
    "cargo_box": ("Cardboard_Box", "Cardboard_Box.glb", (1, 0, 0), 1.,
                  "furkandgn", "cac3c6a666174fbdb217a2475d04c7cb", "base"),
    "branch": ("Northern_Red_Oak_Branch", "Northern_Red_Oak_Branch.glb", (0, 0, 1), 1.,
               "PlantCatalog", "131a4b58b4c648139d4a6ef73d8b5e87", "base"),
    "vendor_cart": ("Mobile_Street_Coffee_Kiosk", "Mobile_Street_Coffee_Kiosk.glb", (0, 0, 1), 1.,
                    "KidBi-Gaming", "b502d7b300fd46269952b0e71e37a9d2", "base"),
}
FOLDER_ALIASES = {"goat": ("groat",)}   # asset bank folder spelled "groat" on some machines
CONTACTS = {"centered_corners": 4, "base": 1}


class AnimalCandidate(Candidate):
    allow_rest_skin = True

    def texture(self, material):
        mat = self.materials[material]
        props = mat.get("pbrMetallicRoughness", {})
        gloss = mat.get("extensions", {}).get("KHR_materials_pbrSpecularGlossiness", {})
        image = self.sample_image(props.get("baseColorTexture") or gloss.get("diffuseTexture"))
        factor = props.get("baseColorFactor") or gloss.get("diffuseFactor") or [1.] * 4
        # Untextured material: flat colour from the factor.
        return (np.full((1, 1, 4), 255, np.uint8) if image is None else image), np.array(factor)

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
    name, filename, axis, scale, credit, uid, *method = SOURCES[label]
    for folder in (label, *FOLDER_ALIASES.get(label, ())):
        path = asset_path(str(Path(r"E:\BuildPhase") / "assets" / folder / "candidates" / name / filename))
        if path.is_file():
            break
    else:
        raise FileNotFoundError(f"ANIMAL_DONOR_MISSING: {path}")
    ASSETS[name] = dict(axis=axis, scale=scale, vehicle_credit=(credit, uid),
                        contact_method=(method or ["centered_corners"])[0], contact_node=None,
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
