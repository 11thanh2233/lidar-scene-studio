"""Preserve measured visibility in the local Datumaro 3D adapter."""
from pathlib import Path
import json
import zipfile


def camera_occlusion(row):
    if row.get("uncertain_foreground_pixels"):
        return None
    status = row.get("visibility_status",row["status"])
    if status in ("PARTIALLY_OCCLUDED_ESTIMATED","FULLY_OCCLUDED_ESTIMATED",
                  "PARTIALLY_OCCLUDED","FULLY_OCCLUDED"):
        return True
    if status in ("NO_OCCLUSION_DETECTED","VISIBLE_RENDERED") and not row.get("truncated"):
        return False
    return None


def object_occlusion(rows):
    applicable = [r for r in rows if r.get("visibility_status",r["status"])!="OUT_OF_VIEW"]
    votes = {camera_occlusion(r) for r in applicable}
    return next(iter(votes)) if len(votes)==1 else None


def write_cvat(exporter, dataset, destination, images=None):
    """Use the installed serializer and correct its legacy default in the staged ZIP."""
    result = exporter(dataset,destination,images=images)
    source = Path(destination)/"annotations.zip"
    replacement = source.with_suffix(".new")
    frames = dataset["frames"]
    with zipfile.ZipFile(source) as archive, zipfile.ZipFile(replacement,"w",zipfile.ZIP_DEFLATED) as fixed:
        for member in archive.infolist():
            content = archive.read(member)
            if member.filename=="annotations/default.json":
                doc = json.loads(content)
                for item in doc["items"]:
                    fid = item["id"] if item["id"] in frames else item["id"].split("_",1)[1]
                    boxes = frames[fid]["boxes"]
                    for ann in item["annotations"]:
                        attrs = ann["attributes"]
                        value = boxes[ann["id"]].get("occluded")
                        if isinstance(value,bool):
                            attrs["occluded"] = value
                        else:
                            attrs.pop("occluded",None)
                content = json.dumps(doc).encode("utf-8")
            fixed.writestr(member,content)
    replacement.replace(source)
    return result
