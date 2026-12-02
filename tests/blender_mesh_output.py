"""Validate independent final meshes, including transformed source curves."""
import sys
from pathlib import Path
import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import string_lights_brush as addon
addon.register()
bpy.ops.object.select_all(action='SELECT')
bpy.ops.object.delete(use_global=False)
settings = bpy.context.scene.string_lights
settings.auto_surface = True
bpy.ops.mesh.primitive_plane_add(size=20, location=(0, 0, 2))
surface = bpy.context.object
settings.lights = True  # Old saved settings must not create light objects.
data = bpy.data.curves.new('Input', 'CURVE')
data.dimensions = '3D'
spline = data.splines.new('POLY')
spline.points.add(2)
for point, co in zip(spline.points, ((0, 0, 0), (1, .2, 0), (2, 0, 0))):
    point.co = (*co, 1)
path = bpy.data.objects.new('Input', data)
bpy.context.collection.objects.link(path)
path.location = (3, 4, 2)
path.rotation_euler.z = .6
path.scale = (1.2, .8, 1)
bpy.context.view_layer.objects.active = path
collections_before = set(bpy.data.collections)
existing_collection = path.users_collection[0]
other_mesh = bpy.data.meshes.new('Other string mesh')
other = bpy.data.objects.new('Other string - keep', other_mesh)
other['string_lights_generated'] = True
existing_collection.objects.link(other)
path['sl_mesh_only'] = True
assert bpy.ops.string_lights.build() == {'FINISHED'}
assert path.type == 'CURVE', 'Release/preview converted before Finish'
assert set(bpy.data.collections) == collections_before
assert len(path.children) == 1
assert bpy.ops.string_lights.build() == {'FINISHED'}
assert other.name in bpy.context.scene.objects, 'Rebuild deleted another string in the same collection'
assert bpy.ops.string_lights.build_meshes() == {'FINISHED'}
objects = [obj for obj in bpy.context.scene.objects if obj not in (surface, other)]
assert set(bpy.data.collections) == collections_before, 'Created a new collection'
assert all(tuple(obj.users_collection) == (existing_collection,) for obj in objects)
assert len(objects) == 2
assert all(obj.type == 'MESH' and obj.parent is None for obj in objects)
cable = bpy.context.active_object
bulbs = next(obj for obj in objects if obj != cable)
assert cable.data != bulbs.data
assert len(cable.data.vertices) > 0 and len(bulbs.data.vertices) > 0
assert len(cable.data.materials) == 1 and len(bulbs.data.materials) == 2
assert not bpy.data.curves, 'Leftover hidden control curves'
assert all(not obj.constraints and not obj.modifiers for obj in objects)
assert all(obj.string_lights_output is None and obj.string_lights_source is None for obj in objects)
bpy.context.view_layer.update()
before = [bulbs.matrix_world @ vertex.co for vertex in bulbs.data.vertices]
assert min(v.x for v in before) > 2, 'Bulbs lost source transform'
cable.location += Vector((5, 0, 0))
settings.spacing = .5
addon.live_tick()
bpy.context.view_layer.update()
after = [bulbs.matrix_world @ vertex.co for vertex in bulbs.data.vertices]
assert before == after, 'Bulbs still linked to cable movement or settings'
bpy.data.objects.remove(cable, do_unlink=True)
assert bulbs.name in bpy.context.scene.objects
addon.unregister()
print('PASS: exactly two independent meshes, transforms/materials preserved, no curve/light leftovers')
