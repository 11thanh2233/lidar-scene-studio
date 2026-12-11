"""best_layouts: layouts never exceed the requested count, never overlap, and a new seed tries new positions."""
from phase2c_layouts import best_layouts


def overlap(a, b, gap):
    return abs(a["x"]-b["x"]) < a["length"]/2+b["length"]/2+gap and abs(a["y"]-b["y"]) < 1


pool = [dict(asset=f"car{i % 3}", index=i, box=dict(x=float(i), y=0., length=4., width=2.)) for i in range(300)]
first = set()
for seed in range(6):
    layouts = list(best_layouts(pool, 2, seed, overlap, .5, budget=8, prefer_variety=True))
    assert layouts and all(1 <= len(layout) <= 2 for layout in layouts)
    for layout in layouts:
        assert not any(overlap(a["box"], b["box"], .5) for i, a in enumerate(layout) for b in layout[i+1:])
    first.add(tuple(p["index"] for p in layouts[0]))
assert len(first) > 1, first
print("OK")
