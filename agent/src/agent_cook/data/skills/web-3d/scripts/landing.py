"""Minimal metre-scale riverside steps for testing the GLB pipeline.

Run blender --background --python web-3d/scripts/landing.py from the workspace.
"""
from pathlib import Path

import bpy

out = Path("dist/assets")
out.mkdir(parents=True, exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.context.scene.unit_settings.system = 'METRIC'


def material(name, color, roughness, metallic=0.0):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    shader = mat.node_tree.nodes.get('Principled BSDF')
    shader.inputs['Base Color'].default_value = (*color, 1.0)
    shader.inputs['Roughness'].default_value = roughness
    shader.inputs['Metallic'].default_value = metallic
    return mat


def stone(name, position, size, surface):
    bpy.ops.mesh.primitive_cube_add(size=1, location=position)
    obj = bpy.context.object
    obj.name = name
    obj.dimensions = size
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    obj.data.materials.append(surface)
    edge = obj.modifiers.new("Worn edges", 'BEVEL')
    edge.width = 0.012
    edge.segments = 3


dry = material("Limestone", (.34, .33, .29), .81)
wet = material("Splash line", (.12, .13, .11), .32)
iron = material("Mooring iron", (.09, .05, .025), .58, .68)
for i in range(6):
    height = (i + 1) * .16
    for j in range(3):
        stone(f"Step-{i}-{j}", ((j-1)*.82, i*.38, height/2), (.816, .379, height), wet if i < 2 else dry)
bpy.ops.mesh.primitive_torus_add(major_radius=.09, minor_radius=.016, location=(.86, 1.88, 1.035),
                                rotation=(1.5708, 0, 0))
bpy.context.object.data.materials.append(iron)
bpy.ops.export_scene.gltf(filepath=str((out / 'landing.glb').resolve()), export_format='GLB',
                          export_apply=True, export_yup=True)
