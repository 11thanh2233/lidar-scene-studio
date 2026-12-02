"""nd.py — bản numpy thuần của 5 hàm scipy.ndimage mà core.py dùng, cho đúng các cách gọi ở đó.

Bản web chạy Python trong trình duyệt; scipy nặng thêm khoảng 14 MB tải về nên ở đó core.py dùng file này thay thế.
Trên máy vẫn dùng scipy. test_selfcheck.py so hai bên trên dữ liệu ngẫu nhiên để chắc là cho cùng kết quả.
"""
from __future__ import annotations

import numpy as np


def _windows(a, size: int, mode: str, **kw):
    r = size // 2
    return np.lib.stride_tricks.sliding_window_view(np.pad(a, r, mode=mode, **kw), (size,) * a.ndim)


def uniform_filter(a, size: int, mode: str = "nearest"):
    assert mode == "nearest" and size % 2 == 1
    return _windows(np.asarray(a, float), size, "edge").mean(axis=(-1, -2))


def minimum_filter(a, size: int):
    assert size % 2 == 1
    return _windows(a, size, "symmetric").min(axis=(-1, -2))  # "reflect" của scipy là "symmetric" của numpy


def binary_closing(mask, structure):
    """Giãn rồi co bằng phần tử cấu trúc toàn 1, kích thước lẻ; ngoài biên coi là 0 như scipy."""
    size = structure.shape[0]
    assert structure.all() and size % 2 == 1 and structure.shape == (size, size)
    grown = _windows(np.asarray(mask, bool), size, "constant", constant_values=False).any(axis=(-1, -2))
    return _windows(grown, size, "constant", constant_values=False).all(axis=(-1, -2))


def label(mask):
    """Gán nhãn vùng liên thông 4 hướng. Trả (nhãn, số vùng); số nhãn cụ thể có thể khác scipy, quan hệ cùng vùng thì giống."""
    mask = np.asarray(mask, bool)
    lab = np.where(mask, np.arange(1, mask.size + 1).reshape(mask.shape), 0)
    big = mask.size + 1
    while True:
        p = np.pad(np.where(mask, lab, big), 1, constant_values=big)
        new = np.minimum.reduce([p[1:-1, 1:-1], p[:-2, 1:-1], p[2:, 1:-1], p[1:-1, :-2], p[1:-1, 2:]])
        new = np.where(mask, new, 0)
        if np.array_equal(new, lab):
            break
        lab = new
    ids = np.unique(lab[mask])
    return np.searchsorted(ids, lab) * mask + mask, len(ids)


def map_coordinates(grid, coords, order: int = 1, mode: str = "nearest"):
    """Nội suy song tuyến tính tại coords (2×n: hàng, cột); ngoài lưới thì lấy giá trị ở mép."""
    assert order == 1 and mode == "nearest"
    r = np.clip(coords[0], 0, grid.shape[0] - 1)
    c = np.clip(coords[1], 0, grid.shape[1] - 1)
    r0, c0 = np.floor(r).astype(int), np.floor(c).astype(int)
    r1, c1 = np.minimum(r0 + 1, grid.shape[0] - 1), np.minimum(c0 + 1, grid.shape[1] - 1)
    fr, fc = r - r0, c - c0
    return (grid[r0, c0] * (1 - fr) * (1 - fc) + grid[r1, c0] * fr * (1 - fc) + grid[r0, c1] * (1 - fr) * fc + grid[r1, c1] * fr * fc)
