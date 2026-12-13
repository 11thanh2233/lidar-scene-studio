"""Textures decode on demand and the shared cache stays under its budget. Run: <project-python> test_texture_cache.py"""
import io

import numpy as np
from PIL import Image

import phase2c_asset
from phase2c_asset import decoded_texture


def png(value):
    data = io.BytesIO()
    Image.fromarray(np.full((64, 64, 3), value, np.uint8)).save(data, "PNG")
    return data.getvalue()


phase2c_asset._textures.clear()
phase2c_asset.TEXTURE_BUDGET = 2*64*64*4   # room for two decoded textures
a = decoded_texture("a", png(10))
assert a.shape == (64, 64, 4) and a[0, 0].tolist() == [10, 10, 10, 255]
assert decoded_texture("a", b"not read on a hit") is a
decoded_texture("b", png(20))
decoded_texture("a", b"not read on a hit")   # a is now the most recently used
decoded_texture("c", png(30))                # over budget: b goes, a stays
assert list(phase2c_asset._textures) == ["a", "c"], list(phase2c_asset._textures)
assert decoded_texture("b", png(20))[0, 0, 0] == 20   # an evicted texture decodes again
phase2c_asset.TEXTURE_BUDGET = 1             # smaller than any texture: the one in use is still returned and kept
assert decoded_texture("d", png(40))[0, 0, 0] == 40 and list(phase2c_asset._textures) == ["d"]
print("test_texture_cache: ok")
