"""Shared label policies for the synchronized P1/P2 preview."""
LANE_VEHICLES = frozenset({"car", "truck", "bus", "trailer", "construction_vehicle", "motorcycle", "bicycle"})
MESH_LANE_VEHICLES = LANE_VEHICLES | {"motorcycle_cargo"}
WHEELED = LANE_VEHICLES - {"construction_vehicle"}
TWO_AXLES_EXPECTED = WHEELED - {"trailer"}
STATIC = frozenset({"barrier", "traffic_cone"})
DEMO_MESH_CLASSES = frozenset({"oak_tree", "goat_warrior", "zombie_dog", "motorcycle_cargo"})
EXTRA_ANIMALS = frozenset({"deer", "dog", "goat", "goat_warrior", "zombie_dog"})
EXTRA_ROADSIDE = frozenset({"branch", "cargo_box", "tire", "vendor_cart", "oak_tree", "debris"})
EXTRA_MESH_CLASSES = EXTRA_ANIMALS | EXTRA_ROADSIDE | {"motorcycle_cargo", "baby_standing"}
PHOTO_CLASSES = LANE_VEHICLES | STATIC | {"pedestrian"}
DETECTOR_CLASSES = frozenset({"car", "pedestrian", "truck", "bus", "motorcycle", "bicycle"})


def canonical_class(label):
    return {"construction_vehivle": "construction_vehicle", "motocycle_cargo": "motorcycle_cargo"}.get(label, label)
