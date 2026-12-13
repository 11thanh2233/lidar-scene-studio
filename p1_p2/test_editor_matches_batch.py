"""Against a running P1–P2 server: the /studio editor (p2_lidar=studio) shows the boxes and the point cloud a batch exports.

    python test_editor_matches_batch.py [http://localhost:8932] [dataset.json]

Makes one 1-frame batch and deletes it. Clear weather only: a batch draws its own weather per scene.
"""
import json
import sys
import time
import urllib.parse
import urllib.request

URL = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8932").rstrip("/") + "/api/"
PICKS = [{"label": "car", "x": 0.5, "y": 12.0, "yaw": None}, {"label": "cow", "x": -3.5, "y": 9.0, "yaw": None},
         {"label": "pedestrian", "x": 3.4, "y": 14.0, "yaw": 1.0}, {"label": "traffic_cone", "x": 0.3, "y": 34.0, "yaw": None}]


def call(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    with urllib.request.urlopen(urllib.request.Request(URL + path, data, {"Content-Type": "application/json"}), timeout=300) as r:
        return json.load(r)


def shown(scene):
    keys = ("label", "x", "y", "yaw", "length", "width", "height", "base", "n")
    return sorted([b[k] for k in keys] for b in scene["boxes"] if b["syn"]), len(scene["after"])


dataset = sys.argv[2] if len(sys.argv) > 2 else call("datasets")[0]["name"]
fid = call("frames?dataset=" + dataset)["frames"][0]["id"]
query = f"dataset={dataset}&scene={fid}&mode=manual&picks={urllib.parse.quote(json.dumps(PICKS))}&seed=42&weather=none"
editor = call("play?" + query + "&p2_lidar=studio")
assert shown(editor) == shown(call("play?" + query + "&p2_lidar=studio")), "the editor answers the same query two ways"

run = call("runs", {"dataset": dataset, "name": "test_editor_matches_batch", "seed": 42, "weather": "none", "manual": {fid: PICKS}})["id"]
try:
    while call("runs/" + run)["status"] == "running":
        time.sleep(0.5)
    scenes = call(f"runs/{run}/scenes")["scenes"]
    batch = call(f"runs/{run}/scene?sid=" + urllib.parse.quote(scenes[0]["id"])) if scenes else {"boxes": [], "after": editor["before"]}
finally:
    call(f"runs/{run}/delete", {})

boxes, points = shown(editor)
assert boxes, "no pick was placed: choose a dataset whose first frame has free road ahead"
assert (boxes, points) == shown(batch), f"editor {boxes} != batch {shown(batch)[0]}"
placed = [b for b in editor["boxes"] if b["syn"]]
if "p1p2_token" in editor:   # the photos: one GLB model per placed box that has a model
    report = call("p1p2/render?token=" + editor["p1p2_token"])
    assert report["lidar_engine"] == "studio" and 0 < report["synthetic_count"] <= len(placed)
print(f"ok: {len(placed)}/{len(PICKS)} placed, editor = batch ({dataset}, frame {fid[:8]})")
