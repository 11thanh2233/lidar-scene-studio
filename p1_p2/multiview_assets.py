"""Read the offline nuScenes multi-view catalog and align calibrated observations."""
from collections import defaultdict
from pathlib import Path
import json
import math

import numpy as np

from strict_masks import file_sha

ROOT = Path(__file__).resolve().parent / 'source_bank' / 'multiview'
SCHEMA = 'p2-multiview-assets-v1'
LABELS = frozenset({'bus', 'truck'})
SIZE_KEYS = ('length', 'width', 'height')


def dimensions_match(a, b):
    return all(math.isclose(float(a[k]), float(b[k]), rel_tol=0, abs_tol=1e-5) for k in SIZE_KEYS)


def yaw_rotation(box):
    c, s = math.cos(box['yaw']), math.sin(box['yaw'])
    return np.array([[c, -s, 0.], [s, c, 0.], [0., 0., 1.]])


def center(box):
    return np.array([box['x'], box['y'], box['z']])


def camera_in_anchor(observation_box, camera, anchor_box):
    """Keep source pixels fixed while mapping their camera to the anchor frame."""
    if not dimensions_match(observation_box, anchor_box):
        raise ValueError('ASSET_OBSERVATION_DIMENSIONS_MISMATCH')
    transform = yaw_rotation(observation_box) @ yaw_rotation(anchor_box).T
    rotation = np.asarray(camera['R'])
    offset = center(observation_box) - transform @ center(anchor_box)
    return {**camera, 'R': (rotation @ transform).tolist(),
            't': (rotation @ offset + camera['t']).tolist()}


def track_key(scene, box):
    instance = box.get('inst')
    if scene and instance and box.get('label') in LABELS:
        return scene, instance, box['label']
    return None


class AssetCatalog:
    def __init__(self, root=ROOT):
        self.root = Path(root)
        self.anchors = {}
        self.observations = defaultdict(list)
        index = self.root / 'asset_index.json'
        if not index.is_file():
            return
        doc = json.loads(index.read_text(encoding='utf-8'))
        if doc['schema'] != SCHEMA:
            raise ValueError('INVALID_MULTIVIEW_ASSET_SCHEMA')
        self.anchors = doc['anchors']
        for entry in doc['observations']:
            key = track_key(entry['scene'], entry['box'])
            if key:
                self.observations[key].append(entry)

    def matches(self, scene, box):
        return (row for row in self.observations.get(track_key(scene, box), ())
                if dimensions_match(box, row['box']))

    def donor(self, core, ds, donor_id):
        """Reuse measured local geometry only when the indexed input still matches."""
        row = self.anchors.get(donor_id)
        if row is None:
            return None
        fid, idx = donor_id.rsplit('#', 1)
        try:
            frame = ds['frames'][fid]
            box = frame['boxes'][int(idx)]
            source = core._abs(ds, frame['bin'])
            stat = source.stat()
            if (row['box'] != box or row['scene'] != frame.get('group')
                    or row['lidar_stamp'] != [stat.st_size, stat.st_mtime_ns]
                    or source.resolve() != Path(row['lidar_path']).resolve()):
                return None
            path = self.root / row['geometry']
            if file_sha(path) != row['geometry_sha256']:
                return None
            with np.load(path, allow_pickle=False) as data:
                points = data['sensor_points']
            return {'id': donor_id, 'group': row['scene'], 'box': box,
                    'pts': points, 'gz': row['ground_z']}
        except (OSError, ValueError, KeyError, IndexError):
            return None
