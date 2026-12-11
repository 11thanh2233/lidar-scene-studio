"""Bounded geometry-only proposals for synchronized mesh placement."""
from dataclasses import dataclass
from functools import lru_cache

import numpy as np


@dataclass(frozen=True)
class MeshClass:
    label: str
    assets: tuple[str, ...]
    anchor_asset: str
    max_instances: int = 6


TRUCK = MeshClass("truck", ("Rusty_Truck", "Truck_Old_One", "LCT_3000", "Civilian_Truck",
                            "Fuel_Truck", "1984_Suzuki_Kei_Truck", "French_Delivery_Van"), "Rusty_Truck")
def mesh_configs(manifest):
    additional = tuple(name for name,row in manifest.items()
                       if row.get("integration",{}).get("mesh_label")=="truck"
                       and row.get("class_mapping")=="truck" and name not in BLOCKED_TRUCKS)
    configs = {"truck":MeshClass("truck",tuple(dict.fromkeys(TRUCK.assets+additional)),TRUCK.anchor_asset)}
    labels = {row.get("integration",{}).get("mesh_label") for row in manifest.values()} - {None,"truck"}
    for label in sorted(labels):
        names = tuple(name for name,row in manifest.items()
                      if row.get("integration",{}).get("mesh_label")==label)
        if names:
            configs[label] = MeshClass(label,names,names[0])
    return configs

# Catalog entries remain visible, with the specific validation still required.
BLOCKED_TRUCKS = {
    "Box_Truck": ("METRIC_SCALE_UNVERIFIED", "ALTERNATE_GLB_LICENSE_UNVERIFIED"),
    "Fire_Truck": ("METRIC_SCALE_UNVERIFIED", "METRIC_WHEEL_CONTACTS_UNVERIFIED", "SHARED_CPU_LOD_UNVALIDATED"),
    "Mercedes_Benz_608": ("METRIC_SCALE_UNVERIFIED", "SHARED_CPU_LOD_UNVALIDATED"),
    "Suzuki_Carry_Kei_Truck_Low_Poly": ("EXACT_VARIANT_AND_METRIC_SCALE_UNVERIFIED",),
    "uHaul_Small_Bed_Truck": ("METRIC_SCALE_UNVERIFIED", "OVERLAPPING_TIRE_SHELLS"),
}


def prioritize_road_poses(ground, rows, asset, order, limit, ground_model=None):
    """Rank likely supported footprints while retaining unrestricted trials."""
    if len(order) <= limit:
        return order
    ordered = [rows[i] for i in order]
    xy = np.array([(p["x"],p["y"]) for p in ordered])
    yaw = np.array([p["yaw"] for p in ordered])
    c,s = np.cos(yaw),np.sin(yaw)
    forward = np.c_[c,s] * asset.size[0]/2
    lateral = np.c_[-s,c] * asset.size[1]/2
    corners = np.stack([xy+x*forward+y*lateral for x,y in ((-1,-1),(-1,1),(1,-1),(1,1))],axis=1)
    surface = ground.walk if ordered[0]["label"] == "pedestrian" else ground.road
    mapped = ground._lookup(surface,corners.reshape(-1,2)).reshape(-1,4).all(axis=1)
    primary = order[mapped]
    if ground_model is not None and len(primary):
        points, tree = ground_model.ground_returns(ordered[0]["label"])
        if len(points):
            anchors = np.concatenate((xy[mapped, None, :], corners[mapped]), axis=1)
            distances, nearest = tree.query(anchors)
            worst_distance = distances.max(axis=1)
            height_range = np.ptp(points[nearest, 2], axis=1)
            # Nearest returns only rank candidates. The robust ground fit
            # and exact footprint checks still decide whether a pose passes.
            weak_support = worst_distance > 1.0
            needs_tilt = height_range > .15
            ranking = np.argsort(weak_support.astype(int) + needs_tilt, kind="stable")
            primary = primary[ranking]
    primary = primary[:limit*4//5]
    remaining = np.ones(len(rows),bool)
    remaining[primary] = False
    return np.r_[primary, order[remaining[order]][:limit-len(primary)]]


def best_layouts(pool, count, seed, overlap, gap, budget=8, prefer_variety=False):
    """Try cheap orders first and reserve some RGB budget for smaller layouts."""
    rng = np.random.default_rng(seed)
    proposals = {}
    banks = {}
    for pose in pool:
        banks.setdefault(pose["asset"],[]).append(pose)
    if count == 1:
        # A single pose cannot overlap another insertion. Advance the legacy
        # seed sequence without building the footprint layouts it would discard.
        if not banks:
            return
        for candidates in (*banks.values(),pool):
            for _ in range(39):
                rng.permutation(len(candidates))
        for _ in range(40):
            for candidates in banks.values():
                rng.permutation(len(candidates))
            rng.permutation(len(pool))
        seen = set()
        remaining = budget
        while remaining:
            for name in rng.permutation(list(banks)):
                bank = banks[name]
                pose = bank[int(rng.integers(len(bank)))]
                key = (pose["asset"],pose["index"])
                if key not in seen:
                    seen.add(key)
                    yield [dict(pose,object_id=1,box=dict(pose["box"]))]
                remaining -= 1
                if not remaining:
                    return
    boxes = [p["box"] for p in pool]
    indices = {id(p): i for i,p in enumerate(pool)}

    @lru_cache(maxsize=65536)
    def conflicts(first, second):
        return overlap(boxes[first], boxes[second], gap)

    def fits(pose, selected):
        index = indices[id(pose)]
        return all(not conflicts(index, indices[id(other)]) for other in selected)

    for candidates in (*banks.values(),pool):
        for attempt in range(40):
            if attempt==0:
                order = sorted(candidates,key=lambda p:p["box"]["x"])
            elif candidates is pool and attempt==1:
                order = sorted(candidates,key=lambda p:p["box"]["length"]*p["box"]["width"])
            else:
                order = [candidates[i] for i in rng.permutation(len(candidates))]
            selected = []
            for pose in order:
                if fits(pose, selected):
                    selected.append(pose)
                    # Layouts are only ever used up to `count` poses (layout[:count]); packing the whole pool
                    # cost millions of overlap tests (about 60 s for 6 car models) for poses that were discarded.
                    if len(selected)>=count:
                        break
            if selected:
                key = tuple(sorted((p["asset"],p["index"]) for p in selected))
                proposals.setdefault(key,selected)
    # Try all available makes in randomized order before spending placements
    # on repeats. Pure and mixed length-first orders remain capacity fallbacks.
    for _ in range(40):
        order = [candidates[i] for candidates in banks.values() for i in rng.permutation(len(candidates))]
        shuffled = [order[i] for i in rng.permutation(len(order))]
        selected = []
        used = set()
        for unique in (True,False):
            for pose in shuffled:
                if unique and pose["asset"] in used:
                    continue
                if fits(pose, selected):
                    used.add(pose["asset"])
                    selected.append(pose)
                    if len(selected)>=count:
                        break
            if len(selected)>=count:
                break
        if selected:
            key = tuple(sorted((p["asset"],p["index"]) for p in selected))
            proposals.setdefault(key,selected)
    # Layouts are capped at `count`, so many tie on length: shuffle by seed so a new seed tries new positions.
    proposals = list(proposals.values())
    ranked = sorted((proposals[i] for i in rng.permutation(len(proposals))),key=len,reverse=True)
    seen = set()
    top = min(count,len(ranked[0]) if ranked else 0)
    if prefer_variety and count>1:
        # Try shorter mixed layouts before filling every slot with one model.
        # A small quota per diversity level leaves room to try other mixes.
        by_variety = {}
        for layout in ranked:
            if len(layout)<top:
                break
            proposal = layout[:count]
            variety = len({p["asset"] for p in proposal})
            if variety>1:
                by_variety.setdefault(variety,[]).append(proposal)
        mixed_budget = budget//2
        for variety in sorted(by_variety,reverse=True):
            emitted = 0
            for proposal in by_variety[variety]:
                key = tuple(sorted((p["asset"],p["index"]) for p in proposal))
                if key in seen:
                    continue
                seen.add(key)
                yield [dict(p,object_id=i,box=dict(p["box"])) for i,p in enumerate(proposal,1)]
                emitted += 1
                if emitted==2 or len(seen)>=mixed_budget:
                    break
            if len(seen)>=mixed_budget:
                break
    # Reserve a trial for each feasible count, then give multi-object and
    # single-object fallback layouts additional trials within the same budget.
    extra = max(0,budget-len(seen)-top)
    for size in range(top,0,-1):
        slots = (budget-len(seen) if top==1 else
                 1 + (extra+1)//2 if size==top else
                 1 + extra//2 if size==1 else 1)
        # Prefer diversity within a count; reserve the final slot for the
        # longest footprint layout so diversity cannot consume the budget.
        choices = [p[:size] for p in ranked if len(p)>=size]
        diverse = sorted(choices,key=lambda p:len({x["asset"] for x in p}),reverse=True)
        distinct = {}
        for p in diverse:
            key = tuple(sorted((x["asset"],x["index"]) for x in p))
            distinct.setdefault(key,p)
        trials = list(distinct.values())
        if size==1:
            # Draw makes uniformly, then draw a pose within each make.
            trials = []
            for _ in range(slots):
                for name in rng.permutation(list(banks)):
                    bank = banks[name]
                    trials.append([bank[int(rng.integers(len(bank)))]])
                    if len(trials)>=slots:
                        break
                if len(trials)>=slots:
                    break
        if size>1 and slots>1 and choices:
            capacity_key = tuple(sorted((x["asset"],x["index"]) for x in choices[0]))
            if capacity_key not in list(distinct)[:slots]:
                trials.insert(slots-1,choices[0])
        emitted = 0
        for layout in trials:
            proposal = layout[:size]
            key = tuple(sorted((p["asset"],p["index"]) for p in proposal))
            if len(proposal)!=size or key in seen:
                continue
            seen.add(key)
            yield [dict(p,object_id=i,box=dict(p["box"])) for i,p in enumerate(proposal,1)]
            if len(seen)>=budget:
                return
            emitted += 1
            if emitted>=slots:
                break
