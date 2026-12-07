"""Offline CPU triangle renderer for the Phase 2B experiment."""
import math

import cv2
import numpy as np

from camera_composite_step5_v2 import NEAR_PLANE_M, camera_xyz, near_intersection, uv


def pose_matrix(box):
    c, s = math.cos(box["yaw"]), math.sin(box["yaw"])
    transform = np.eye(4)
    transform[:3, :3] = [[c, -s, 0], [s, c, 0], [0, 0, 1]]
    transform[:3, 3] = [box["x"], box["y"], box["z"]-box["height"]/2]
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
            for i in np.flatnonzero((hi>lo).all(axis=1)):
                face = faces[ids[i]]
                layer.put(px[i], tri[i, :, 2], attributes[face], (*lo[i], *hi[i]), material, shade[ids[i]])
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
