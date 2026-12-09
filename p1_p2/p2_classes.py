"""Shared label policies for the synchronized P1/P2 preview."""
LANE_VEHICLES = frozenset({"car", "truck", "bus", "trailer", "construction_vehicle", "motorcycle", "bicycle"})
WHEELED = LANE_VEHICLES - {"construction_vehicle"}
TWO_AXLES_EXPECTED = WHEELED - {"trailer"}
STATIC = frozenset({"barrier", "traffic_cone"})
PHOTO_CLASSES = LANE_VEHICLES | STATIC | {"pedestrian"}
DETECTOR_CLASSES = frozenset({"car", "pedestrian", "truck", "bus", "motorcycle", "bicycle"})


def canonical_class(label):
    return {"construction_vehivle": "construction_vehicle"}.get(label, label)
