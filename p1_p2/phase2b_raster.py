"""Offline CPU triangle renderer for the Phase 2B experiment."""
import math

import cv2
import numpy as np

from camera_composite_step5_v2 import NEAR_PLANE_M, box_R, camera_xyz, near_intersection, uv


def pose_matrix(box):
    transform = np.eye(4)
    rotation = box_R(box)
    transform[:3, :3] = rotation
    transform[:3, 3] = np.asarray([box["x"], box["y"], box["z"]])-rotation[:,2]*box["height"]/2
    return transform


def transform_points(points, transform):
    return points @ transform[:3, :3].T + transform[:3, 3]


def clip_triangle(xyz, texcoords):
    polygon = []
    for i in range(3):
        j = (i+1) % 3
        a, b = xyz[i], xyz[j]
        a_visible, b_visible = a[2] >= NEAR_PLANE_M, b[2] >= NEAR_PLANE_M
        if a_visible:
            polygon.append((a, texcoords[i]))
        if a_visible != b_visible:
            t = (NEAR_PLANE_M-a[2])/(b[2]-a[2])
            polygon.append((near_intersection(a, b), texcoords[i]*(1-t)+texcoords[j]*t))
    for i in range(1, len(polygon)-1):
        tri = [polygon[k] for k in (0, i, i+1)]
        yield np.array([v for v, _ in tri]), np.array([u for _, u in tri])


class RasterLayer:
    def __init__(self, shape, appearance=None):
        self.depth = np.full(shape, np.inf, np.float32)
        self.uv = np.zeros((*shape, 2), np.float32)
        self.material = np.full(shape, -1, np.int8)
        self.shade = np.zeros(shape, np.float32)
        self.appearance = appearance
        self.normal = np.zeros((*shape, 3), np.float32) if appearance else None
        width = getattr(appearance, "extra_width", 0)
        self.extra = np.zeros((*shape, width), np.float32) if width else None

    def put(self, xy, z, attributes, bounds, material, shade):
        x0, y0, x1, y1 = bounds
        a, b = xy[1]-xy[0], xy[2]-xy[0]
        det = a[0]*b[1]-a[1]*b[0]
        if abs(det) < 1e-9:
            return
        yy, xx = np.ogrid[y0:y1, x0:x1]
        u = ((xx-xy[0, 0])*b[1]-(yy-xy[0, 1])*b[0])/det
        v = (a[0]*(yy-xy[0, 1])-a[1]*(xx-xy[0, 0]))/det
        w = 1-u-v
        inside = (u >= -1e-7) & (v >= -1e-7) & (w >= -1e-7)
        y, x = inside.nonzero()
        if not len(y):
            return
        bary = np.column_stack([w[y, x], u[y, x], v[y, x]]) / z
        inv_z = bary.sum(axis=1)
        depth = 1/inv_z
        y, x = y+y0, x+x0
        win = depth < self.depth[y, x]
        if not win.any():
            return
        y, x = y[win], x[win]
        interpolated = (bary[win] @ attributes)/inv_z[win, None]
        visible_depth = depth[win]
        if self.extra is not None:
            keep = self.appearance.visible_material(material, interpolated)
            y, x, interpolated, visible_depth = y[keep], x[keep], interpolated[keep], visible_depth[keep]
            self.extra[y, x] = interpolated[:, 5:]
        self.depth[y, x] = visible_depth
        self.uv[y, x] = interpolated[:, :2]
        if self.normal is not None:
            self.normal[y, x] = interpolated[:, 2:5]
        self.material[y, x] = material
        self.shade[y, x] = shade

    def put_many(self, px, z, attributes, lo, hi, material, shade, chunk=2_000_000):
        """Rasterize many triangles of one material; same buffers as calling put() on each of them in order.

        px (T,3,2) pixel corners, z (T,3) camera depths, attributes (T,3,k), lo/hi (T,2) = [x, y] pixel bounds,
        shade (T,). put() costs about 30 µs of Python per triangle and a GLB has tens of thousands of them, so the
        per-triangle loop was most of the time of one camera render. Triangles are taken in runs of at most
        `chunk` candidate pixels to bound memory; runs are applied in order.
        """
        a, b = px[:, 1]-px[:, 0], px[:, 2]-px[:, 0]
        det = a[:, 0]*b[:, 1]-a[:, 1]*b[:, 0]
        size = hi-lo
        ids = np.flatnonzero(~(np.abs(det) < 1e-9))
        if not len(ids):
            return
        total = np.cumsum(size[ids, 0]*size[ids, 1])
        W = self.depth.shape[1]
        for run in np.split(ids, np.searchsorted(total, np.arange(chunk, total[-1], chunk))):
            if not len(run):
                continue
            # every pixel of every bounding box, triangle by triangle, row by row: the order put() visits them
            bw = size[run, 0]
            n = bw*size[run, 1]
            local = np.repeat(np.arange(len(run)), n)
            k = np.arange(n.sum())-np.repeat(np.cumsum(n)-n, n)
            t = run[local]
            yy, xx = lo[t, 1]+k//bw[local], lo[t, 0]+k % bw[local]
            dx, dy = xx-px[t, 0, 0], yy-px[t, 0, 1]
            u = (dx*b[t, 1]-dy*b[t, 0])/det[t]
            v = (a[t, 0]*dy-a[t, 1]*dx)/det[t]
            w = 1-u-v
            inside = np.flatnonzero((u >= -1e-7) & (v >= -1e-7) & (w >= -1e-7))
            t, y, x = t[inside], yy[inside], xx[inside]
            bary = np.column_stack([w[inside], u[inside], v[inside]])/z[t]
            inv_z = bary.sum(axis=1)
            depth = 1/inv_z
            # put() only writes a pixel that is nearer than the buffer, and the buffer only gets nearer
            front = np.flatnonzero(depth < self.depth[y, x])
            if not len(front):
                continue
            t, y, x, bary, inv_z, depth = t[front], y[front], x[front], bary[front], inv_z[front], depth[front]

            def interpolate(rows):
                corner, weight = attributes[t[rows]], bary[rows]
                return (weight[:, 0, None]*corner[:, 0]+weight[:, 1, None]*corner[:, 1]
                        +weight[:, 2, None]*corner[:, 2])/inv_z[rows, None]

            rows = np.arange(len(t))
            interpolated = None
            if self.extra is not None:
                interpolated = interpolate(rows)
                keep = self.appearance.visible_material(material, interpolated)
                rows, interpolated = rows[keep], interpolated[keep]
                if not len(rows):
                    continue
            # Per pixel, replay put()'s test "depth < float32 buffer" over the fragments in order. The buffer ends
            # at the smallest float32 depth m. A later fragment replaces the holder of m only when its own depth
            # is below m before rounding, so the survivor is the last such fragment, else the first one that rounds to m.
            pixel = y[rows]*W+x[rows]
            order = np.argsort(pixel, kind="stable")
            sorted_pixel, d = pixel[order], depth[rows][order]
            d32 = d.astype(np.float32)
            starts = np.flatnonzero(np.r_[True, sorted_pixel[1:] != sorted_pixel[:-1]])
            m = np.repeat(np.minimum.reduceat(d32, starts), np.diff(np.r_[starts, len(d)]))
            ties = d32 == m
            position = np.arange(len(d))
            below = np.maximum.reduceat(np.where(ties & (d < m), position, -1), starts)
            first = np.minimum.reduceat(np.where(ties, position, len(d)), starts)
            win = order[np.where(below >= 0, below, first)]
            interpolated = interpolate(rows[win]) if interpolated is None else interpolated[win]
            rows = rows[win]
            y, x = y[rows], x[rows]
            if self.extra is not None:
                self.extra[y, x] = interpolated[:, 5:]
            self.depth[y, x] = depth[rows]
            self.uv[y, x] = interpolated[:, :2]
            if self.normal is not None:
                self.normal[y, x] = interpolated[:, 2:5]
            self.material[y, x] = material
            self.shade[y, x] = shade[t[rows]]

    def finish(self, asset):
        if self.appearance is not None:
            return self.appearance.shade(asset, self)
        rgba = np.zeros((*self.depth.shape, 4), np.float32)
        for index in np.unique(self.material):
            if index < 0:
                continue
            select = self.material == index
            tex, factor = asset.texture(int(index))
            xy = ((self.uv[select] % 1)*[tex.shape[1], tex.shape[0]]-.5).astype(np.float32)
            # remap length is limited by OpenCV's fixed-point dimensions.
            samples = [cv2.remap(tex, values[:, 0, None], values[:, 1, None], cv2.INTER_LINEAR,
                                 borderMode=cv2.BORDER_WRAP)[:, 0].astype(np.float32)/255
                       for values in np.array_split(xy, math.ceil(len(xy)/24000))]
            color = np.concatenate(samples)
            # Base color texture is sRGB; diffuse shading is applied in linear space.
            rgb = color[:, :3] ** 2.2 * factor[:3] * self.shade[select, None]
            alpha = color[:, 3]*factor[3] if asset.materials[index].get("alphaMode") == "BLEND" else 1
            rgba[select, :3] = np.clip(rgb, 0, 1) ** (1/2.2)
            rgba[select, 3] = alpha
        return rgba


def render(asset, transform, camera, background, appearance=None, capture_rgba=False):
    h, w = background.shape[:2]
    layers = (RasterLayer((h, w), appearance), RasterLayer((h, w), appearance))
    clipped = 0
    light = np.array([.25, -.30, .92])
    light /= np.linalg.norm(light)
    for part in asset.parts:
        points = camera_xyz(transform_points(part["v"], transform), camera)
        faces = part["f"]
        depth = points[faces, 2]
        front = depth.min(axis=1) >= NEAR_PLANE_M
        crossing = ~front & (depth.max(axis=1) >= NEAR_PLANE_M)
        world_normals = part["n"] @ transform[:3, :3].T
        attributes = np.c_[part["uv"], world_normals] if appearance else part["uv"]
        if getattr(appearance, "extra_width", 0):
            tangent = part["tangent"].copy()
            tangent[:, :3] = tangent[:, :3] @ transform[:3, :3].T
            attributes = np.c_[attributes, tangent, part["extra_uv"]]
        normals = world_normals[faces].mean(axis=1)
        direction = (normals @ light)/np.maximum(np.linalg.norm(normals, axis=1), 1e-10)
        shade = .65 + .35*np.maximum(0., direction)
        material = part["mat"]
        layer = layers[asset.materials[material].get("alphaMode") == "BLEND"]

        ids = np.flatnonzero(front)
        if len(ids):
            tri = points[faces[ids]]
            px = uv(tri.reshape(-1, 3), camera).reshape(-1, 3, 2)
            lo = np.maximum(np.ceil(px.min(axis=1)).astype(int), [0, 0])
            hi = np.minimum(np.floor(px.max(axis=1)).astype(int)+1, [w, h])
            keep = np.flatnonzero((hi > lo).all(axis=1))
            layer.put_many(px[keep], tri[keep][:, :, 2], attributes[faces[ids[keep]]], lo[keep], hi[keep],
                           material, shade[ids[keep]])
        for i in np.flatnonzero(crossing):
            face = faces[i]
            for t, tex in clip_triangle(points[face], attributes[face]):
                px = uv(t, camera)
                lo = np.maximum(np.ceil(px.min(axis=0)).astype(int), [0, 0])
                hi = np.minimum(np.floor(px.max(axis=0)).astype(int)+1, [w, h])
                if (hi > lo).all():
                    layer.put(px, t[:, 2], tex, (*lo, *hi), material, shade[i])
                    clipped += 1
    opaque, glass = layers
    has_opaque = np.isfinite(opaque.depth)
    composed = background.copy()
    opaque_rgb = opaque.finish(asset)
    composed[has_opaque] = np.rint(opaque_rgb[has_opaque, :3]*255).astype(np.uint8)
    isolated = None
    if capture_rgba:
        isolated = np.zeros((*background.shape[:2], 4), np.uint8)
        isolated[has_opaque, :3] = composed[has_opaque]
        isolated[has_opaque, 3] = 255
    del opaque_rgb
    glass_rgb = glass.finish(asset)
    has_glass = (glass.depth < opaque.depth) & (glass_rgb[:, :, 3]>0)
    alpha = glass_rgb[has_glass, 3, None]
    src = glass_rgb[has_glass, :3]*255
    composed[has_glass] = np.rint(src*alpha+composed[has_glass]*(1-alpha)).astype(np.uint8)
    if isolated is not None:
        isolated[has_glass, :3] = composed[has_glass]
        glass_only = has_glass & ~has_opaque
        isolated[glass_only] = np.rint(glass_rgb[glass_only]*255).astype(np.uint8)
    output_depth = np.where(has_glass, glass.depth, opaque.depth)
    info = dict(near_plane_clipped_triangles=clipped, nearest_glass_pixels=int(has_glass.sum()))
    if isolated is not None:
        info["isolated_rgba"] = isolated
    return composed, output_depth, info


if __name__ == "__main__":   # self-check: put_many() must leave the buffers put() leaves, triangle by triangle
    rng = np.random.default_rng(7)
    shape, count = (96, 128), 4000
    centre = rng.uniform([0, 0], [shape[1], shape[0]], (count, 1, 2))
    px = centre+rng.normal(0, rng.choice([.6, 3, 25], (count, 1, 1)), (count, 3, 2))
    px[::7] = np.round(px[::7])                    # shared pixel-centre vertices: exact depth ties
    px[1::7] = px[::7][:len(px[1::7])]             # the same triangle twice in a row
    z = rng.uniform(4, 60, (count, 1))+rng.uniform(0, .5, (count, 3))
    z[1::7] = z[::7][:len(z[1::7])]
    z[2::7] = np.float32(z[2::7])+rng.choice([0, 1e-7, -1e-7], (len(z[2::7]), 3))   # ties inside float32 rounding
    attributes = rng.uniform(0, 1, (count, 3, 2))
    shade = rng.uniform(.6, 1, count)
    lo = np.maximum(np.ceil(px.min(axis=1)).astype(int), [0, 0])
    hi = np.minimum(np.floor(px.max(axis=1)).astype(int)+1, [shape[1], shape[0]])
    keep = np.flatnonzero((hi > lo).all(axis=1))
    one, many, runs = RasterLayer(shape), RasterLayer(shape), RasterLayer(shape)
    for i in keep:
        one.put(px[i], z[i], attributes[i], (*lo[i], *hi[i]), 3, shade[i])
    many.put_many(px[keep], z[keep], attributes[keep], lo[keep], hi[keep], 3, shade[keep])
    runs.put_many(px[keep], z[keep], attributes[keep], lo[keep], hi[keep], 3, shade[keep], chunk=5000)
    for other in (many, runs):
        assert np.array_equal(one.depth, other.depth) and np.array_equal(one.material, other.material)
        assert np.array_equal(one.shade, other.shade) and np.allclose(one.uv, other.uv, atol=1e-6, rtol=0)
    assert np.isfinite(one.depth).mean() > .5
    print("phase2b_raster.py: ok")
