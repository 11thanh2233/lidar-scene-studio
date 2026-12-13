"""Hand placement answered in two steps (p2_stage=lidar, then the full request) must give the answer of one full request.
Uses the real project data and GLB bank; changes no file of the project.
Run: <project-python> test_lidar_first.py --project <project> --bank-dir <bank> [--blender <Blender>]
"""
from pathlib import Path
import argparse, hashlib, json, sys


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--project", type=Path, required=True); ap.add_argument("--bank-dir", type=Path, required=True)
    ap.add_argument("--blender", type=Path, default=Path("/Applications/Blender.app/Contents/MacOS/Blender"))
    ap.add_argument("--dataset", default="nusc_plus.json"); ap.add_argument("--scene", default="9fcdc52b791045e99c623c5fc643331f")
    a = ap.parse_args(); project = a.project.resolve()
    sys.path.insert(0, str(project))
    import app, p1p2
    from manual_mesh import CAMERAS, play
    bridge = p1p2.Bridge(app, project, a.bank_dir, Path(sys.executable).resolve(), 4, a.blender); mesh = bridge.mesh_review

    def q(picks, weather, stage=None):
        return {"dataset": [a.dataset], "scene": [a.scene], "mode": ["manual"], "seed": ["42"], "weather": [weather], "rate": ["25"],
                "picks": [json.dumps(picks)], **({"p2_stage": [stage]} if stage else {})}

    def full(picks, weather):
        v = play(mesh, q(picks, weather)); token = v.pop("p1p2_token"); v.pop("p1p2_ver", None); v["stats"].pop("ms", None)
        return v, [hashlib.sha1(mesh.image(token, c, "after", "")[0]).hexdigest() for c in CAMERAS]

    try:
        layouts = ([{"label": "car", "x": 0.5, "y": 14.0, "yaw": None}],                                                        # placed
                   [{"label": "car", "x": -0.1, "y": 11.3, "yaw": None}, {"label": "car", "x": -0.1, "y": 20.5, "yaw": None}],   # the second is hidden behind the first
                   [{"label": "car", "x": 3.0, "y": -40.0, "yaw": None}])                                                        # nothing placed
        for picks in layouts:
            for weather in ("none", "rain"):
                one = full(picks, weather)
                play(mesh, q([{"label": "tire", "x": 6.0, "y": 9.0, "yaw": None}], "none"))   # another query in between: nothing may be left over from it
                draft = play(mesh, q(picks, weather, "lidar"))
                two = full(picks, weather)
                assert draft.get("p1p2_draft") and "p1p2_token" not in draft, "the LiDAR step must not make a camera snapshot"
                assert draft["after"] == two[0]["after"] and draft["picks"] == two[0]["picks"], "point cloud of the LiDAR step differs from the final one"
                assert json.dumps(one, sort_keys=True, default=str) == json.dumps(two, sort_keys=True, default=str), "two steps differ from one full request"
                assert picks is not layouts[0] or two[0]["picks"][0].get("placed"), "nothing placed: point P1P2_ASSETS at the GLB folder (default: assets/ at the repo root)"
                print("ok", weather, [p.get("placed") for p in two[0]["picks"]])
        for name in ("", "Gerobak_Lumpia", "Mobile_Street_Coffee_Kiosk"):   # a class with two models: each name loads its own model
            row = play(mesh, q([{"label": "vendor_cart", "x": -0.87, "y": 11.05, "yaw": None, "asset": name}], "none", "lidar"))["picks"][0]
            assert not row.get("placed") or not name or row["asset"] == name, f"asked for {name}, got {row.get('asset')}"
            print("ok vendor_cart", name or "(any)", row.get("placed"), row.get("asset"))
    finally:
        bridge.close()
    print("test_lidar_first: ok")


if __name__ == "__main__":
    main()
