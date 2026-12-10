"""Single headless Blender Cycles CPU render; run inside Blender."""
import json
from pathlib import Path
import sys
import time

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree
import numpy as np


def material(root, spec):
    mat=bpy.data.materials.new("Rusty | embedded specular-glossiness")
    mat.use_nodes=True
    nodes=mat.node_tree.nodes
    nodes.clear()
    link=mat.node_tree.links.new
    def vector_math(op):
        n=nodes.new("ShaderNodeVectorMath"); n.operation=op
        return n
    def texture(key):
        n=nodes.new("ShaderNodeTexImage")
        n.image=bpy.data.images.load(str(root/spec[key+"_path"]))
        n.image.colorspace_settings.name="sRGB"
        n.image.alpha_mode="CHANNEL_PACKED"
        tex=nodes.new("ShaderNodeTexCoord")
        link(tex.outputs["UV"],n.inputs["Vector"])
        return n
    diffuse=texture("diffuse")
    gloss=texture("specular_gloss")
    spec_color=vector_math("MULTIPLY")
    link(gloss.outputs["Color"],spec_color.inputs[0])
    spec_color.inputs[1].default_value=spec["specularFactor"]
    attenuation=vector_math("SUBTRACT")
    attenuation.inputs[0].default_value=(1,1,1)
    link(spec_color.outputs["Vector"],attenuation.inputs[1])
    d_factor=vector_math("MULTIPLY")
    link(diffuse.outputs["Color"],d_factor.inputs[0])
    d_factor.inputs[1].default_value=spec["diffuseFactor"][:3]
    d_color=vector_math("MULTIPLY")
    link(d_factor.outputs["Vector"],d_color.inputs[0])
    link(attenuation.outputs["Vector"],d_color.inputs[1])
    rough=nodes.new("ShaderNodeMath")
    rough.operation="MULTIPLY_ADD"
    link(gloss.outputs["Alpha"],rough.inputs[0])
    rough.inputs[1].default_value=-spec["glossinessFactor"]
    rough.inputs[2].default_value=1.
    lambert=nodes.new("ShaderNodeBsdfDiffuse")
    link(d_color.outputs["Vector"],lambert.inputs["Color"])
    surface=nodes.new("ShaderNodeBsdfAnisotropic")
    link(spec_color.outputs["Vector"],surface.inputs["Color"])
    link(rough.outputs[0],surface.inputs["Roughness"])
    add=nodes.new("ShaderNodeAddShader")
    link(lambert.outputs[0],add.inputs[0]); link(surface.outputs[0],add.inputs[1])
    output=nodes.new("ShaderNodeOutputMaterial")
    link(add.outputs[0],output.inputs["Surface"])
    return mat


def mesh_object(name, vertices, faces):
    mesh=bpy.data.meshes.new(name)
    mesh.from_pydata(vertices.tolist(),[],faces.tolist())
    mesh.update()
    obj=bpy.data.objects.new(name,mesh)
    bpy.context.collection.objects.link(obj)
    return obj


def pick_device():
    """GPU when Blender finds one (OptiX/CUDA on NVIDIA, HIP on AMD, Metal on Apple, oneAPI on Intel), else CPU."""
    prefs=bpy.context.preferences.addons["cycles"].preferences
    for kind in ("OPTIX","CUDA","HIP","METAL","ONEAPI"):
        try: prefs.compute_device_type=kind
        except TypeError: continue           # backend not built into this Blender
        prefs.refresh_devices()
        gpus=[d for d in prefs.devices if d.type==kind]
        if gpus:
            for d in prefs.devices: d.use = d.type==kind
            return "GPU",f"{kind}: "+", ".join(d.name for d in gpus)
    prefs.compute_device_type="NONE"
    return "CPU","CPU"


def main():
    root=Path(sys.argv[sys.argv.index("--")+1])
    job=json.loads((root/"calibration.json").read_text(encoding="utf-8"))
    parts=np.load(root/"input.npz")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene=bpy.context.scene
    bank = {}
    if "materials" in job:
        for name,spec in job["materials"].items():
            if "converted" in spec:
                bank[name] = [material(root,spec["converted"])]
                continue
            known = set(bpy.data.materials)
            bpy.ops.import_scene.gltf(filepath=spec["source"])
            imported = {m.name:m for m in bpy.data.materials if m not in known}
            bank[name] = [imported[label] for label in spec["names"]]
            for obj in list(bpy.data.objects):
                bpy.data.objects.remove(obj,do_unlink=True)
    else:
        mat=material(root,job["material"])
    points,faces=[],[]
    for i in range(job["count"]):
        v, f, uv=parts[f"v{i}"],parts[f"f{i}"],parts[f"uv{i}"]
        obj=mesh_object(f"Truck GLB primitive {i}",v,f)
        if bank:
            name, index = job["primitives"][i]
            obj.data.materials.append(bank[name][index])
        else:
            obj.data.materials.append(mat)
        channels = [uv]
        if f"extra{i}" in parts:
            extra = parts[f"extra{i}"]
            channels.extend(extra[:,j:j+2] for j in range(0,extra.shape[1],2))
        for j, coords in enumerate(channels):
            layer=obj.data.uv_layers.new(name="UVMap" if j==0 else f"UVMap.{j:03d}")
            for loop in obj.data.loops:
                u, v_coord = coords[loop.vertex_index]
                layer.data[loop.index].uv=(float(u), 1.-float(v_coord))
        for face in obj.data.polygons:
            face.use_smooth=True
        n=parts[f"n{i}"]
        obj.data.normals_split_custom_set_from_vertices((n/np.maximum(np.linalg.norm(n,axis=1)[:,None],1e-10)).tolist())
        assert len(obj.data.polygons)==len(f)
        offset=sum(map(len,points))
        points.append(v);faces.append(f+offset)
    all_v=np.concatenate(points)
    assert sum(map(len,faces))==job["triangles"]
    bvh=BVHTree.FromPolygons(all_v.tolist(),np.concatenate(faces).tolist(),all_triangles=True)
    ground=mesh_object("Measured road plane",parts["ground"],np.array([[0,1,2,3]]))
    ground.is_shadow_catcher=True
    ground_mat=bpy.data.materials.new("Neutral road proxy")
    ground_mat.diffuse_color=(.19,.19,.19,1)
    ground.data.materials.append(ground_mat)
    fx,fy,cx,cy=job["k"][0][0],job["k"][1][1],job["k"][0][2],job["k"][1][2]
    camera=bpy.data.cameras.new("Calibrated nuScenes camera")
    camera.sensor_fit="HORIZONTAL"
    camera.sensor_width=36
    camera.lens=fx*36/1600
    camera.shift_x=(800-cx)/1600
    camera.shift_y=(cy-450)/1600
    camera.clip_start=1
    scene.camera=bpy.data.objects.new("Calibrated camera",camera)
    scene.collection.objects.link(scene.camera)
    scene.render.resolution_x=1600;scene.render.resolution_y=900
    scene.render.resolution_percentage=100
    scene.render.pixel_aspect_y=fx/fy
    lighting=job.get("lighting") or dict(ambient=.49, sky=[.68,.73,.82], key=1700, size=9, key_rgb=[1,.96,.89])
    world=bpy.data.worlds.new("Local daylight approximation")
    world.use_nodes=True
    world.node_tree.nodes["Background"].inputs["Color"].default_value=(*lighting["sky"],1)
    world.node_tree.nodes["Background"].inputs["Strength"].default_value=lighting["ambient"]
    scene.world=world
    center=Vector((all_v.min(0)+all_v.max(0))/2)
    up=Vector(job["world_up"])
    source=bpy.data.lights.new("Large diffuse sky key","AREA")
    source.energy=lighting["key"];source.size=lighting["size"]
    source.color=lighting["key_rgb"]
    lum=bpy.data.objects.new("Sky key",source);scene.collection.objects.link(lum)
    lum.location=center+up*7+Vector((-3,0,2))
    lum.rotation_euler=(center-lum.location).to_track_quat("-Z","Y").to_euler()
    device,device_name=pick_device()
    scene.render.engine="CYCLES";scene.cycles.device=device
    scene.cycles.samples=24;scene.cycles.use_denoising=True
    scene.render.threads_mode="FIXED";scene.render.threads=6
    scene.render.film_transparent=True
    scene.view_settings.view_transform="Standard"
    scene.render.image_settings.file_format="PNG";scene.render.image_settings.color_mode="RGBA"
    scene.render.filepath=str(root/"cycles_layer.png")
    bpy.context.view_layer.update()
    from bpy_extras.object_utils import world_to_camera_view
    def project(q):
        result=world_to_camera_view(scene,scene.camera,Vector(q))
        return [result.x*1600,(1-result.y)*900]
    q=parts["cuboid"]
    expected=np.column_stack([cx+fx*q[:,0]/(-q[:,2]),cy-fy*q[:,1]/(-q[:,2])])
    front=q[:,2]<-1
    error=float(np.max(np.abs(np.asarray([project(p) for p in q[front]])-expected[front])))
    assert error<.005,error
    start=time.perf_counter()
    bpy.ops.render.render(write_still=True)
    elapsed=time.perf_counter()-start
    def ray(x,y):
        return Vector(((x-cx)/fx,(cy-y)/fy,-1))
    origin=Vector((0,0,0))
    expected=expected[front]
    low=np.maximum(np.floor(expected.min(0)).astype(int)-12,0)
    high=np.minimum(np.ceil(expected.max(0)).astype(int)+12,[1600,900])
    xx,yy=np.meshgrid(np.arange(low[0],high[0],4),np.arange(low[1],high[1],4))
    hits=[bvh.ray_cast(ray(x,y),ray(x,y))[0] for x,y in zip(xx.flat,yy.flat)]
    lidar_xy=np.asarray([project(q) for q in parts["lidar"]])
    lidar_hits=[bvh.ray_cast(origin,ray(x,y))[0] is not None for x,y in lidar_xy]
    np.savez(root/"silhouette.npz",x=xx.ravel(),y=yy.ravel(),hits=[p is not None for p in hits],
             z=[-p.z if p is not None else np.inf for p in hits],lidar_xy=lidar_xy,lidar_hits=lidar_hits)
    metrics=dict(version=bpy.app.version_string,device=device_name,samples=24,threads=6,render_seconds=elapsed,
                 max_cuboid_projection_error_px=error)
    (root/"cycles_metrics.json").write_text(json.dumps(metrics,indent=2),encoding="utf-8")


if __name__=="__main__":
    main()
