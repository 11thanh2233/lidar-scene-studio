"""Build a file://-compatible review from completed Phase 2C artifacts only."""
import json
from pathlib import Path

from phase2c_asset import OUTPUT


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def case_data(folder):
    datum = read(folder/"result.json")
    cameras = {}
    for name, cam in datum["cameras"].items():
        path = folder/name
        files = {kind: (path/file).relative_to(OUTPUT).as_posix() for kind,file in (
            ("original","original.jpg"),("rgb","composite.png"),("mask","instances.png"),
            ("depth","depth_preview.png"),("cuboid","cuboids.png"),("numeric","depth.npz")) if (path/file).is_file()}
        isolated = {p.stem.rsplit("_",1)[-1]:p.relative_to(OUTPUT).as_posix() for p in sorted(path.glob("isolated_*.png"))}
        near = path/"nearby_vehicle.jpg"
        cameras[name] = dict(files=files, isolated=isolated, nearby=near.relative_to(OUTPUT).as_posix() if near.is_file() else None,
                             rows=[dict(id=r["id"], status=r["status"], reason=r.get("reason"),
                             real=r.get("real_occluded_pixels",0), synthetic=r.get("synthetic_occluded_pixels",0),
                             visible=r.get("visible_pixels",0)) for r in cam["records"]])
    return dict(label=folder.name, cameras=cameras, lidar=(folder/"lidar_bev.png").relative_to(OUTPUT).as_posix(),
                result=(folder/"result.json").relative_to(OUTPUT).as_posix(),
                rgb=datum["rgb_objects"], geometry=datum["lidar_objects"], seconds=datum["seconds"],
                rss=datum["memory"]["sampled_peak_rss_mib"], source=datum.get("asset_source"),
                placements=[[g["box"][k] for k in ("x","y","yaw")] for g in datum["geometry"]])


def main():
    bank = read(OUTPUT/"asset_manifest.json")
    payload = {"assets":[], "references":[]}
    for name,row in bank.items():
        payload["assets"].append(dict(name=name, state=row["qc"]["state"], reasons=row["qc"]["reasons"],
              provenance=row["provenance"], dimensions=row["dimensions_native_m"], triangles=row["triangles"],
              source_path=row["path"], sha256=row["sha256"],
              image=f"{name}/diagnostic.jpg", lod=row["diagnostic"]["preview_lod_only"],
              cases=[case_data(OUTPUT/result["directory"]) for result in row["benchmarks"]]))
    payload["references"] = [case_data(x) for x in sorted(OUTPUT.glob("*_white_reference")) if (x/"result.json").exists()]
    template = Path(__file__).with_name("phase2c_review.html").read_text(encoding="utf-8")
    data = json.dumps(payload, ensure_ascii=False).replace("<","\u003c")
    (OUTPUT/"review.html").write_text(template.replace("/*__REVIEW_DATA__*/",data),encoding="utf-8")


if __name__=="__main__":
    main()
