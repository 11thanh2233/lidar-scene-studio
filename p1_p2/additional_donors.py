"""Audited roadside and animal GLBs shared by the two Studio datasets."""
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path

import numpy as np

from animal_donors import AnimalCandidate
from phase2c_asset import ASSETS, require


MANIFEST = json.loads(Path(__file__).with_name("additional_assets.json").read_text(encoding="utf-8"))


def source_path(row):
    return Path(os.environ.get("P1P2_ASSETS", "E:/BuildPhase/assets")) / row["path"]


def checked_source(row):
    path = source_path(row)
    with path.open("rb") as data:
        require(hashlib.file_digest(data,"sha256").hexdigest()==row["sha256"],"ASSET_SHA256_MISMATCH")
    with path.with_name("license.txt").open("rb") as data:
        require(hashlib.file_digest(data,"sha256").hexdigest()==row["license_sha256"],"ASSET_LICENSE_SHA256_MISMATCH")
    return path


def additional_catalog():
    classes = {}
    for name,row in MANIFEST.items():
        reason = row.get("reason")
        if reason is None:
            try:
                checked_source(row)
            except (OSError,ValueError) as error:
                reason = str(error)
        classes.setdefault(row["label"],{})[name] = dict(
            status="BLOCKED" if reason else ("REVIEW_ONLY" if row.get("review_only") else "SYNC_REVIEW_AVAILABLE"),
            reasons=[reason] if reason else [],
            source_class=row["label"], sha256=row["sha256"], dimensions_m=row.get("dimensions_m"),
            demo_only=bool(row.get("review_only")), training_export_allowed=False)
    return classes


@lru_cache(maxsize=17)
def additional_asset(label,name):
    row = MANIFEST[name]
    require(row["label"]==label and not row.get("reason"),"ASSET_NOT_AVAILABLE_FOR_SYNTHETIC_CLASS")
    path = checked_source(row)
    ASSETS[name] = dict(axis=row["axis"],scale=row["scale"],contact_method=row["contact"],
                        contact_node=None,contact_material=None,download_credit=row["credit"])
    asset = AnimalCandidate(path)
    require(not asset.rejected and np.allclose(asset.size,row["dimensions_m"],atol=1e-5),
            "ASSET_REVIEW_APPROVAL_MISMATCH")
    return asset
