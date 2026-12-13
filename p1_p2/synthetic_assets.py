"""Studio synthetic classes and model availability, independent of datasets."""
from functools import cached_property

from animal_donors import CONTACTS, SOURCES, animal_asset
from additional_donors import additional_asset, additional_catalog
from compound_donors import CLASS as CARGO_CLASS, RECIPES, MotorcycleCargo
from p2_classes import DEMO_MESH_CLASSES, PHOTO_CLASSES


AVAILABLE = frozenset({"SYNC_REVIEW_AVAILABLE", "REVIEW_ONLY"})


def annotate_pose(pose, label, dataset, frame, scene, world_from_reference, **provenance):
    pose.update(synthetic_category=label, original_native_category=None, mapped_native_category=None,
                asset_id=pose["asset"], asset_sha256=pose["mesh_sha256"],
                world_transform=None if world_from_reference is None else world_from_reference@pose["transform"],
                provenance=dict(dataset=dataset,frame=frame,scene=scene,**provenance))


def mesh_sources(asset):
    return {"components": asset.sources} if hasattr(asset,"sources") else {}


class SyntheticAssets:
    def __init__(self, bridge):
        self.bridge = bridge

    @cached_property
    def cargo_assemblies(self):
        service = self.bridge.mesh_reviews.get("motorcycle")
        if service is None:
            return {}
        assemblies = {}
        for name,(motorcycle,cargo,scale) in RECIPES.items():
            try:
                bike = service.assets[motorcycle]
                box = additional_asset("cargo_box",cargo)
                assemblies[name] = MotorcycleCargo(name,bike,box,scale)
            except (OSError,KeyError,ValueError) as exc:
                assemblies[name] = str(exc)
        return assemblies

    @cached_property
    def catalog(self):
        import mesh

        services = self.bridge.mesh_reviews
        added = additional_catalog()
        labels = PHOTO_CLASSES | services.keys() | set(mesh.names()) | SOURCES.keys() | added.keys()
        output = {}
        for label in sorted(labels):
            assets = {name: dict(row) for name, row in services[label].bank.items()} if label in services else {}
            assets.update(added.get(label,{}))
            if label in SOURCES:
                name = SOURCES[label][0]
                try:
                    asset = animal_asset(label)
                    if len(asset.contacts) != CONTACTS[asset.policy["contact_method"]] or asset.rejected:
                        raise ValueError("ANIMAL_HOOF_CONTACTS_UNVERIFIED: " + ", ".join(asset.rejected))
                    assets[name] = dict(status="REVIEW_ONLY", sha256=asset.sha256, source_class=label,
                                        dimensions_m=asset.size, reasons=[], training_export_allowed=False)
                except (OSError, ValueError, KeyError) as exc:
                    assets[name] = dict(status="BLOCKED", reasons=[str(exc)], training_export_allowed=False)
            for row in assets.values():
                if row["status"] in AVAILABLE and row.get("source_class") != label:
                    row.update(status="BLOCKED", reasons=["INCOMPATIBLE_CLASS_MAPPING"])
            output[label] = assets
        if self.cargo_assemblies:
            output[CARGO_CLASS] = {
                name: (dict(status="BLOCKED", reasons=[asset], source_class=CARGO_CLASS)
                       if isinstance(asset,str) else dict(status="REVIEW_ONLY", reasons=[],
                           source_class=CARGO_CLASS, sha256=asset.sha256, dimensions_m=asset.size,
                           components=asset.sources)) | dict(demo_only=True, training_export_allowed=False)
                for name,asset in self.cargo_assemblies.items()
            }
        return output

    def asset(self, label, name):
        row = self.catalog.get(label, {}).get(name, {})
        if row.get("status") not in AVAILABLE:
            raise ValueError("ASSET_NOT_AVAILABLE_FOR_SYNTHETIC_CLASS")
        if label in SOURCES and name == SOURCES[label][0]:   # a class can also have audited extra models; those load by name below
            return animal_asset(label)
        if label == CARGO_CLASS:
            return self.cargo_assemblies[name]
        if label not in self.bridge.mesh_reviews:
            return additional_asset(label,name)
        return self.bridge.mesh_reviews[label].assets[name]

    def bank(self, *, explicit=False, labels=None, asset_name=""):
        entries = {}
        for label, assets in self.catalog.items():
            if labels and label not in labels:
                continue
            for name, row in assets.items():
                if asset_name and name!=asset_name:
                    continue
                selectable = row["status"] == "SYNC_REVIEW_AVAILABLE" or (
                    row["status"] == "REVIEW_ONLY" and (explicit or label in SOURCES or
                                                        (labels and label in DEMO_MESH_CLASSES)))
                if selectable:
                    if name in entries:
                        raise ValueError(f"AMBIGUOUS_SYNTHETIC_ASSET_ID: {name}")
                    entries[name] = (label, self.asset(label, name))
        return entries
