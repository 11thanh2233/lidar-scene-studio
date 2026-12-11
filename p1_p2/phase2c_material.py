"""Evaluate the truck bank's glTF materials on the shared CPU rasterizer."""
import math
import zlib

import cv2
import numpy as np

import p2_render as p2
from phase2b_appearance import (camera_response, estimate_camera, measured_shadows,
                               sample_texture, to_linear, to_srgb, unit)


def sample_linear_channels(texture, uv):
    pixel = (uv%1)*[texture.shape[1], texture.shape[0]]-.5
    pos = np.floor(pixel).astype(int)
    f = pixel-pos
    values = np.zeros((len(uv), 4), np.float32)
    for dx, dy in ((0,0), (1,0), (0,1), (1,1)):
        fac = (f[:,0] if dx else 1-f[:,0])*(f[:,1] if dy else 1-f[:,1])
        values += texture[(pos[:,1]+dy)%texture.shape[0], (pos[:,0]+dx)%texture.shape[1]] * (fac[:,None]/255)
    return values


class PBR:
    extra_width = 10

    def __init__(self, asset, cam, context=None):
        self.asset = asset
        self.cam = cam
        self.context = context or dict(exposure=1.12, color_balance=np.ones(3),
                                       road_rgb=np.array([.46, .46, .46]))
        self.light = unit(np.array([[.3, -.25, .92]]))[0]
        self.footprints = None
        # Mip levels depend only on the asset's textures: keep them on the asset, not on this per-render object,
        # so each level is resized once instead of once per camera render.
        self.mipmap = vars(asset).setdefault("_mipmap", {})

    def sample(self, ref, data, *, srgb=False):
        transform = ref.get("extensions", {}).get("KHR_texture_transform", {})
        index = transform.get("texCoord", ref.get("texCoord", 0))
        lo = 0 if index==0 else 9+2*(index-1)
        uv = data[:, lo:lo+2]
        if transform:
            angle = transform.get("rotation", 0)
            c, s = math.cos(angle), math.sin(angle)
            uv = (uv*np.asarray(transform.get("scale", [1, 1]))) @ [[c, s], [-s, c]] + transform.get("offset", [0, 0])
        texture = self.asset.sample_image(ref)
        if self.footprints is not None:
            repeat = max(map(abs, transform.get("scale", [1,1])))
            width = max(texture.shape[:2])*repeat*self.footprints[index]
            level = int(np.clip(np.floor(np.log2(max(width,1))),0,6))
            if level:
                key = (ref["index"], level)
                if key not in self.mipmap:
                    self.mipmap[key] = cv2.resize(texture,(max(1,texture.shape[1]>>level),max(1,texture.shape[0]>>level)),
                                                  interpolation=cv2.INTER_AREA)
                texture = self.mipmap[key]
        return sample_texture(texture, uv) if srgb else sample_linear_channels(texture, uv)

    def base(self, mat, data):
        ext = mat.get("extensions", {}).get("KHR_materials_pbrSpecularGlossiness")
        p = mat.get("pbrMetallicRoughness", {})
        factor = p.get("baseColorFactor", [1, 1, 1, 1]) if ext is None else ext.get("diffuseFactor", [1]*4)
        ref = p.get("baseColorTexture") if ext is None else ext.get("diffuseTexture")
        if ref is None:
            return np.broadcast_to(np.asarray(factor), (len(data), 4)).copy()
        return self.sample(ref, data, srgb=True)*factor

    def visible_material(self, index, data):
        material = self.asset.materials[index]
        mode = material.get("alphaMode", "OPAQUE")
        if mode=="OPAQUE":
            return np.ones(len(data), bool)
        alpha = self.base(material, data)[:, 3]
        return alpha >= material.get("alphaCutoff", .5) if mode=="MASK" else alpha>1/255

    def pbr_terms(self, mat, data, albedo):
        properties = mat.get("pbrMetallicRoughness", {})
        extensions = mat.get("extensions", {})
        spec = extensions.get("KHR_materials_specular", {})
        gloss = extensions.get("KHR_materials_pbrSpecularGlossiness")
        if gloss is not None:
            ref = gloss.get("specularGlossinessTexture")
            packed = self.sample(ref, data, srgb=True) if ref else np.ones((len(data), 4))
            return albedo, packed[:, :3]*gloss.get("specularFactor", [1]*3), 1-packed[:, 3]*gloss.get("glossinessFactor", 1)
        mr = properties.get("metallicRoughnessTexture")
        packed = self.sample(mr, data) if mr else np.ones((len(data), 4))
        metal = packed[:, 2:3]*properties.get("metallicFactor", 1)
        rough = packed[:, 1]*properties.get("roughnessFactor", 1)
        specular = spec.get("specularFactor", 1.)
        if "specularTexture" in spec:
            specular = specular*self.sample(spec["specularTexture"], data)[:, 3:4]
        tint = np.asarray(spec.get("specularColorFactor", [1,1,1]))
        if "specularColorTexture" in spec:
            tint = tint*self.sample(spec["specularColorTexture"], data, srgb=True)[:, :3]
        return albedo*(1-metal), np.clip(.04*specular*tint*(1-metal)+albedo*metal,0,1), rough

    def shade(self, asset, layer):
        rgba = np.zeros((*layer.depth.shape, 4), np.float32)
        for i in np.unique(layer.material):
            if i<0:
                continue
            m = asset.materials[i]
            select = layer.material==i
            y, x = np.nonzero(select)
            data = np.c_[layer.uv[select], layer.normal[select], layer.extra[select]]
            self.footprints = []
            for uv in (layer.uv, *(layer.extra[:,:,j:j+2] for j in (4,6,8))):
                # Typical same-material neighboring UV footprint. Seams and
                # silhouette jumps do not set the mip level on the whole body.
                dy, dx = np.minimum(y+1,select.shape[0]-1),np.minimum(x+1,select.shape[1]-1)
                a = np.linalg.norm(uv[y,dx]-uv[y,x],axis=1)
                b = np.linalg.norm(uv[dy,x]-uv[y,x],axis=1)
                both = (layer.material[y,dx]==i) & (layer.material[dy,x]==i) & (a<.2) & (b<.2)
                self.footprints.append(float(np.percentile(np.maximum(a[both],b[both]),60)) if both.any() else 0.)
            base = self.base(m, data)
            diffuse, f0, rough = self.pbr_terms(m, data, base[:, :3])
            _, rays = p2.rays(self.cam, np.c_[x,y])
            view = -unit(rays)
            n = unit(data[:, 2:5])
            n = np.where((np.sum(n*view, axis=1)<0)[:, None], -n, n)
            if "normalTexture" in m:
                ref = m["normalTexture"]
                ns = self.sample(ref, data)[:, :3]*2-1
                ns[:, :2] *= ref.get("scale", 1)
                tangent = unit(data[:,5:8]-n*np.sum(data[:,5:8]*n, axis=1)[:,None])
                bitangent = np.cross(n, tangent)*data[:,8:9]
                mapped = unit(tangent*ns[:,0:1]+bitangent*ns[:,1:2]+n*ns[:,2:3])
                n = np.where(np.abs(data[:,8:9])>.5, mapped, n)
            nl = np.clip(n@self.light, 0, 1)
            nv = np.clip((n*view).sum(axis=1), 0, 1)
            nh = np.clip((unit(view+self.light)*n).sum(axis=1), 0, 1)
            sky = np.clip((2*n*nv[:, None]-view)[:,2], 0, 1)
            occlusion = np.ones((len(data),1))
            if "occlusionTexture" in m:
                ref = m["occlusionTexture"]
                occlusion -= ref.get("strength",1)*(1-self.sample(ref,data)[:,0:1])
            fresnel = f0+(1-f0)*(1-nv[:,None])**5
            illumination = (.53+.13*(.5+.5*n[:,2])+.25*nl)[:,None]
            transmission = fresnel*(.17+.21*sky[:,None] + .26*nl[:,None]*nh[:,None]**(3+46*(1-rough[:,None])**2))
            color = diffuse*illumination*(.34+.66*occlusion)+transmission
            color += (.025*to_linear(self.context["road_rgb"]))*np.maximum(0,-n[:,2:3])
            coat = m.get("extensions", {}).get("KHR_materials_clearcoat", {})
            color += coat.get("clearcoatFactor", 0.)*.10*nh[:,None]**(8+62*(1-coat.get("clearcoatRoughnessFactor",0.))**2)
            if "emissiveFactor" in m:
                emissive = np.asarray(m["emissiveFactor"])*m.get("extensions", {}).get(
                    "KHR_materials_emissive_strength", {}).get("emissiveStrength", 1)
                if "emissiveTexture" in m:
                    emissive = emissive*self.sample(m["emissiveTexture"], data, srgb=True)[:, :3]
                color += emissive
            color *= self.context["exposure"]*self.context["color_balance"]
            srgb = to_srgb(color)
            veil = .006 if self.context.get("night") else .03
            rgba[select,:3] = np.clip((1-veil)*srgb+veil*(.35+.25*self.context["road_rgb"]),0,1)
            rgba[select,3] = base[:,3] if m.get("alphaMode")=="BLEND" else 1
        self.footprints = None
        return rgba

    def finish_camera(self, scene, poses, cam, before, composite, owner):
        if not (owner>0).any():
            return composite
        context = estimate_camera(before, owner, scene, cam)
        shadowed = before
        if not p2.nighttime(scene.frame):
            shadowed, _ = measured_shadows(scene, before, owner, cam, poses)
        return camera_response(composite, shadowed, owner, context, zlib.crc32(str(cam["t"]).encode()))


def camera_appearance(scene, asset, poses, camera, image):
    # Compute material exposure once per camera from the scene around the
    # projected boxes. The later camera-response pass uses exact pixel masks.
    h, w = image.shape[:2]
    approximate = np.zeros((h,w),np.uint8)
    for pose in poses:
        projection = p2.projection(pose["box"], camera,w,h)
        if projection:
            x,y,a,b = projection["roi"]
            approximate[y:b,x:a] = 1
    context = estimate_camera(image,approximate,scene,camera) if approximate.any() else None
    if context is not None and p2.nighttime(scene.frame):
        # Estimate ambient exposure from calibrated returns on the nearby road.
        # Bright signs and street lamps are not diffuse surface references.
        near = cv2.dilate(approximate, np.ones((121, 121), np.uint8)) > 0
        xy, _ = p2.m.projected_points(scene.model.p, camera, w, h)
        x, y = xy.T
        road = image[y, x][near[y, x] & (approximate[y, x] == 0)]
        if len(road) < 24:
            road = image[near & (approximate == 0)]
        ambient = np.median(road, axis=0)/255 if len(road) else np.full(3, .10)
        context.update(night=True, road_rgb=ambient,
                       exposure=float(np.clip(np.mean(to_linear(ambient))/.18, .025, .50)),
                       color_balance=np.clip(ambient/max(ambient.mean(), .015), .72, 1.28))
    return PBR(asset,camera,context)
