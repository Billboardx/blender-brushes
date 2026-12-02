"""Run: blender --background --factory-startup --python tests/blender_smoke.py"""
import sys
from pathlib import Path
import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import string_lights_brush as addon

addon.register()
bpy.ops.object.select_all(action='SELECT')
bpy.ops.object.delete(use_global=False)
bpy.ops.mesh.primitive_cube_add()
surface = bpy.context.object
settings = bpy.context.scene.string_lights
settings.surface = surface
settings.spacing = .15
settings.rotation = 3.14
settings.auto_close = False


def cable(points):
    data = bpy.data.curves.new('Test cable', 'CURVE')
    data.dimensions = '3D'
    spline = data.splines.new('POLY')
    spline.points.add(len(points) - 1)
    for point, co in zip(spline.points, points):
        point.co = (*co, 1)
    obj = bpy.data.objects.new('Test cable', data)
    bpy.context.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    return obj


def assert_cube_clear(obj):
    evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = evaluated.to_mesh()
    try:
        inside = [v for v in mesh.vertices
                  if max(abs(c) for c in evaluated.matrix_world @ v.co) < .9999]
        assert not inside, f'{obj.name}: {len(inside)} vertices inside cube'
    finally:
        evaluated.to_mesh_clear()


path = cable([(-.8, 0, 1.02), (-.3, .2, 1.02), (.4, 0, 1.02),
              (.95, .1, 1.02), (1.02, .1, .9), (1.02, 0, .2), (1.02, .2, -.7)])
assert bpy.ops.string_lights.build() == {'FINISHED'}
assert len(path.string_lights_output.objects) == 1
assert path.string_lights_surface == surface
assert path.data.splines[0].type == 'POLY'
assert_cube_clear(path)
assert_cube_clear(path.string_lights_output.objects[0])
first = addon.curve_signature(path)
curve_count = len(bpy.data.curves)
for _ in range(3):
    bpy.ops.string_lights.build()
assert addon.curve_signature(path) == first, 'Repeated builds drift'
assert len(bpy.data.curves) == curve_count, 'Source curve datablocks leaked'

settings.cable_radius = .007
addon.live_tick()
assert path.data.bevel_depth == settings.cable_radius
assert_cube_clear(path)
settings.lights = True
settings.colored = False
settings.light_color = (.3, .6, .9)
addon.live_tick()
lights = [obj for obj in path.string_lights_output.objects if obj.type == 'LIGHT']
assert lights
assert all(abs(obj.data.color[0] - .3) < 1e-5 for obj in lights)
settings.lights = False
addon.live_tick()
assert len(path.string_lights_output.objects) == 1
assert not any(obj.type == 'LIGHT' for obj in path.string_lights_output.objects)
settings.live_update = False
settings.cable_radius = .003
addon.live_tick()
assert abs(path.data.bevel_depth - .007) < 1e-6
settings.live_update = True
addon.live_tick()
assert abs(path.data.bevel_depth - .003) < 1e-6
settings.spacing = 100
addon.live_tick()
assert len(path.string_lights_output.objects[0].data.vertices) == 0, 'Stale bulbs after spacing change'
settings.spacing = .15
addon.live_tick()

# Edits become a new fitting source on return to Object Mode.
point = path.data.splines[0].points[0]
point.co.y += .1
addon.live_tick()
assert addon.curve_signature(path) != first
assert_cube_clear(path)

settings.auto_close = True
loop = cable([(-.5, -.5, 1.02), (.5, -.5, 1.02), (.5, .5, 1.02),
              (-.5, .5, 1.02), (-.49, -.49, 1.02)])
bpy.ops.string_lights.build()
assert loop.data.splines[0].use_cyclic_u
assert_cube_clear(loop)

# A sphere exercises changing surface normals rather than planar projection.
bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, location=(4, 0, 0))
sphere = bpy.context.object
settings.surface = sphere
settings.auto_close = False
arc = cable([(4, 0, 1.03), (4.5, 0, .9), (4.9, 0, .5), (5.03, 0, 0)])
bpy.ops.string_lights.build()
tree = addon.surface_tree(sphere, bpy.context.evaluated_depsgraph_get())
for obj in (arc, arc.string_lights_output.objects[0]):
    evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = evaluated.to_mesh()
    for vertex in mesh.vertices:
        world = evaluated.matrix_world @ vertex.co
        contact, normal, _, _ = tree.find_nearest(world)
        assert (world - contact).dot(normal) >= -1e-4, 'Geometry inside sphere'
    evaluated.to_mesh_clear()

# Auto detection: draw from one cube onto a separate, higher cube.
settings.surface = None
settings.auto_surface = True
bpy.ops.mesh.primitive_cube_add(location=(2, 0, 1))
second = bpy.context.object
bpy.context.view_layer.update()
multi = cable([(-.8, -.5, 1.02), (.2, -.5, 1.02), (.9, -.5, 1.02),
               (.98, -.5, 1.1), (.98, -.5, 1.8), (1.02, -.5, 2.02), (2, -.5, 2.02)])
bpy.ops.string_lights.build()
targets = addon.surface_targets(multi, settings)
assert surface in targets and second in targets
assert not any(obj.get('string_lights_generated') for obj in targets)
evaluated = multi.evaluated_get(bpy.context.evaluated_depsgraph_get())
mesh = evaluated.to_mesh()
for vertex in mesh.vertices:
    world = evaluated.matrix_world @ vertex.co
    assert not (abs(world.x - 2) < .9999 and abs(world.y) < .9999 and abs(world.z - 1) < .9999), 'Cable inside second cube'
    assert max(abs(c) for c in world) >= .9999, 'Cable inside first cube'
evaluated.to_mesh_clear()

# Continuing appends source points on the same object, preserving the output collection.
identity = multi.as_pointer()
collection = multi.string_lights_output
points = addon.source_points(multi)
points.extend([Vector((2.4, -.5, 2.02)), Vector((2.8, -.5, 2.02))])
addon.set_stroke_points(multi, points)
bpy.ops.string_lights.build()
assert multi.as_pointer() == identity
assert multi.string_lights_output == collection
assert len(collection.objects) == 1
assert addon.source_points(multi)[-1].x > 2.7
before_cancel = addon.curve_signature(multi)
preview = cable(points + [Vector((2.9, 0, 2.02))])
bpy.ops.string_lights.build()
# A drawing preview has no output objects; discard only its curve as the modal tool does.
preview_collection = preview.string_lights_output
for obj in list(preview_collection.objects):
    mesh = obj.data
    bpy.data.objects.remove(obj, do_unlink=True)
    if mesh.users == 0:
        bpy.data.meshes.remove(mesh)
bpy.data.collections.remove(preview_collection)
addon.discard_preview(preview)
assert addon.curve_signature(multi) == before_cancel

addon.unregister()
assert not bpy.app.timers.is_registered(addon.live_tick)
assert addon.surface_changed not in bpy.app.handlers.depsgraph_update_post
print('PASS: surface clearance, live controls, multiple surfaces, continuation, cancel, reload cleanup')
