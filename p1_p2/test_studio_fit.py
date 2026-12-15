"""GLB in the photos at the size of the Studio's LiDAR box (manual_mesh.fit_size, manual_mesh.scaled)."""
from types import SimpleNamespace

import numpy as np

from manual_mesh import fit_size, scaled


def test_fit_size():
    # car model 4.5 long, box 4.0 long: uniform 0.889 along the length, the rest within ±15 % of that
    k, swap, _ = fit_size([4.5, 2.0, 1.5], [4.0, 1.8, 1.4])
    assert not swap and np.allclose(k[0] * 4.5, 4.0) and np.allclose(k * [4.5, 2.0, 1.5], [4.0, 1.8, 1.4])
    # a person far thinner than the box keeps the height, the footprint stretches by 15 % at most
    k, swap, _ = fit_size([0.45, 0.64, 1.87], [0.7, 0.7, 1.75])
    assert np.isclose(k[2] * 1.87, 1.75) and np.all(k / k[2] <= 1.15 + 1e-9)
    # a barrier modelled across (0.4 long, 2 wide) is turned a quarter to lie along a 2 m box
    k, swap, _ = fit_size([0.4, 2.0, 1.0], [2.0, 0.4, 1.0])
    assert swap and np.allclose(k, 1)


def test_scaled_copy():
    part = dict(v=np.array([[1., 0, 0], [0, 1, 0], [0, 0, 1]]), n=np.array([[1., 1, 0]]) / 2 ** .5,
                tangent=np.zeros((1, 4)), f=np.array([[0, 1, 2]]), _ray_tree=object())
    a = SimpleNamespace(parts=[part], size=np.array([1., 1, 1]), contacts={"w": (np.ones((1, 3)), np.ones((1, 3)))},
                        used_vertices=part["v"])
    b = scaled(a, np.array([2., 1, 1]))
    assert np.allclose(b.size, [2, 1, 1]) and np.allclose(b.parts[0]["v"][0], [2, 0, 0]) and "_ray_tree" not in b.parts[0]
    assert np.isclose(np.linalg.norm(b.parts[0]["n"][0]), 1) and np.allclose(a.parts[0]["v"][0], [1, 0, 0])   # the original is untouched


if __name__ == "__main__":
    test_fit_size(); test_scaled_copy(); print("ok")
