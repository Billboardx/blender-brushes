bl_info = {
    "name": "String Lights Brush", "author": "Blender Brush Tools",
    "version": (1, 5, 0), "blender": (4, 2, 0),
    "location": "View3D > Sidebar > String Lights",
    "description": "Draw cables with randomly oriented bulbs and optional real lights",
    "category": "Add Curve",
}

import math
import random
import json
import re
import threading
import queue
import urllib.request
import urllib.error
import time
import hashlib
import importlib
import sys
from pathlib import Path
import bpy
import gpu
from gpu_extras.batch import batch_for_shader
from bpy.props import BoolProperty, FloatProperty, IntProperty, PointerProperty, FloatVectorProperty, StringProperty, EnumProperty
from mathutils import Vector, Quaternion
from mathutils.bvhtree import BVHTree
from mathutils.geometry import interpolate_bezier, intersect_line_plane
from bpy_extras import view3d_utils
from . import updater

LIVE_SIGNATURES = {}
DRAWING = False
SURFACE_REVISIONS = {}
UPDATING = False
BLENDER_VERSION = tuple(bpy.app.version)


@bpy.app.handlers.persistent
def surface_changed(scene, depsgraph):
    for update in depsgraph.updates:
        if isinstance(update.id, bpy.types.Object) and update.id.type == 'MESH' and update.is_updated_geometry:
            obj = update.id.original
            if not obj.get('string_lights_generated'):
                key = obj.as_pointer()
                SURFACE_REVISIONS[key] = SURFACE_REVISIONS.get(key, 0) + 1


def live_signature(path, settings):
    values = tuple(str(getattr(settings, prop)) for prop in SLSettings.__annotations__
                   if prop not in {'repository', 'update_status', 'continue_end'})
    targets = surface_targets(path, settings)
    return (curve_signature(path), tuple(tuple(row) for row in path.matrix_world), values,
            tuple((target.as_pointer(), tuple(tuple(row) for row in target.matrix_world),
                   SURFACE_REVISIONS.get(target.as_pointer(), 0)) for target in targets))


def live_tick():
    if DRAWING or UPDATING or bpy.context.mode != 'OBJECT' or not hasattr(bpy.context.scene, 'string_lights'):
        return .3
    settings = bpy.context.scene.string_lights
    path = bpy.context.active_object
    if settings.live_update and valid_path(path) and path.get('sl_managed'):
        signature = live_signature(path, settings)
        key = path.as_pointer()
        if LIVE_SIGNATURES.get(key) != signature:
            try:
                bpy.ops.string_lights.build()
            except Exception as error:
                print('String Lights live update:', error)
            # Avoid repeated errors; retry when the user makes another change.
            LIVE_SIGNATURES[key] = live_signature(path, settings)
    return .3


def profile_mesh(name, profile, segments=12):
    vertices = []
    for z, radius in profile:
        vertices.extend((radius * math.cos(i * math.tau / segments),
                         radius * math.sin(i * math.tau / segments), z)
                        for i in range(segments))
    faces = []
    for ring in range(len(profile) - 1):
        for i in range(segments):
            a = ring * segments + i
            b = ring * segments + (i + 1) % segments
            faces.append((a, b, b + segments, a + segments))
    faces.extend((tuple(reversed(range(segments))),
                  tuple((len(profile) - 1) * segments + i for i in range(segments))))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    for polygon in mesh.polygons:
        polygon.use_smooth = len(polygon.vertices) == 4
    return mesh


def path_points(obj):
    spline = obj.data.splines[0]
    if spline.type == 'BEZIER':
        points = spline.bezier_points
        result = []
        pairs = len(points) if spline.use_cyclic_u else len(points) - 1
        for i in range(pairs):
            a, b = points[i], points[(i + 1) % len(points)]
            result.extend(interpolate_bezier(a.co, a.handle_right, b.handle_left, b.co, 24)[:-1])
        result.append(points[0 if spline.use_cyclic_u else -1].co.copy())
    else:
        result = [p.co.xyz for p in spline.points]
        if spline.use_cyclic_u:
            result.append(result[0].copy())
    return [obj.matrix_world @ p for p in result]


def spaced_points(points, spacing, limit):
    distance = spacing * 0.5
    traversed = 0.0
    count = 0
    for a, b in zip(points, points[1:]):
        delta = b - a
        length = delta.length
        if length < 1e-8:
            continue
        while distance <= traversed + length and count < limit:
            yield a + delta * ((distance - traversed) / length), delta.normalized()
            count += 1
            distance += spacing
        traversed += length


class SLSettings(bpy.types.PropertyGroup):
    live_update: BoolProperty(name="Live update", default=True)
    auto_surface: BoolProperty(name="Auto-detect all surfaces", default=True)
    continue_end: EnumProperty(name="Continue from", items=[('END', 'End', 'Extend the last endpoint'), ('START', 'Start', 'Extend the first endpoint')], default='END')
    surface: PointerProperty(name="Surface", type=bpy.types.Object, poll=lambda self, obj: obj.type == 'MESH' and not obj.get('string_lights_generated'))
    auto_close: BoolProperty(name="Join nearby ends", default=True)
    close_distance: FloatProperty(name="Join distance", default=0.08, min=0.001, subtype='DISTANCE')
    smooth: BoolProperty(name="Smooth cable", default=True)
    smooth_passes: IntProperty(name="Stroke smoothing", default=2, min=0, max=10)
    spacing: FloatProperty(name="Bulb spacing", default=0.18, min=0.01, subtype='DISTANCE')
    cable_radius: FloatProperty(name="Cable radius", default=0.002, min=0.0001, subtype='DISTANCE')
    bulb_size: FloatProperty(name="Bulb length", default=0.035, min=0.005, subtype='DISTANCE')
    rotation: FloatProperty(name="Random rotation", default=1.1, min=0, max=math.pi, subtype='ANGLE')
    seed: IntProperty(name="Random seed", default=1, min=0)
    limit: IntProperty(name="Maximum bulbs", default=150, min=1, max=1000)
    lights: BoolProperty(name="Add real lights", default=False)
    energy: FloatProperty(name="Power per bulb (W)", default=0.15, min=0, max=1000)
    light_radius: FloatProperty(name="Light radius", default=0.008, min=0.001, subtype='DISTANCE')
    colored: BoolProperty(name="Random light colors", default=True)
    light_color: FloatVectorProperty(name="Custom light color", subtype='COLOR', size=3, default=(1, .73, .4), min=0, max=1)
    repository: StringProperty(name="GitHub repository", default='https://github.com/Billboardx/blender-brushes', description='https://github.com/owner/repository')
    update_status: StringProperty(default='Check GitHub for a newer release')
    surface_offset: FloatProperty(name="Surface clearance", default=0.001, min=0, subtype='DISTANCE')
    cable_material: PointerProperty(name="Cable", type=bpy.types.Material)
    socket_material: PointerProperty(name="Sockets", type=bpy.types.Material)
    bulb_material: PointerProperty(name="Bulbs", type=bpy.types.Material)


def valid_path(obj):
    return (obj and obj.type == 'CURVE' and len(obj.data.splines) == 1
            and obj.data.splines[0].type in {'POLY', 'BEZIER'}
            and len(obj.data.splines[0].points if obj.data.splines[0].type == 'POLY'
                    else obj.data.splines[0].bezier_points) >= 2)


def prepare_path(path, settings):
    spline = path.data.splines[0]
    bezier = spline.type == 'BEZIER'
    points = [p.co.copy() if bezier else p.co.xyz.copy()
              for p in (spline.bezier_points if bezier else spline.points)]
    cyclic = spline.use_cyclic_u
    distance = (path.matrix_world @ points[0] - path.matrix_world @ points[-1]).length
    if settings.auto_close and len(points) >= 3 and distance <= settings.close_distance:
        cyclic = True
        if distance < 1e-6 and len(points) > 3:
            points.pop()
            bezier = False  # Rebuild to remove the duplicate seam control point.
    if settings.smooth and not bezier:
        for _ in range(settings.smooth_passes):
            points = [(points[(i - 1) % len(points)] + p * 2 + points[(i + 1) % len(points)]) / 4
                      if cyclic or 0 < i < len(points) - 1 else p
                      for i, p in enumerate(points)]
        path.data.splines.remove(spline)
        spline = path.data.splines.new('BEZIER')
        spline.bezier_points.add(len(points) - 1)
        for point, co in zip(spline.bezier_points, points):
            point.co = co
            point.handle_left_type = point.handle_right_type = 'AUTO'
    spline.use_cyclic_u = cyclic
    path.data.resolution_u = 16


def ensure_materials(settings):
    for prop, name in (('cable_material', 'String Lights - Cable'),
                       ('socket_material', 'String Lights - Sockets'),
                       ('bulb_material', 'String Lights - Bulbs')):
        if getattr(settings, prop) is None:
            # Only create/name the material; never modify shader or color defaults.
            setattr(settings, prop, bpy.data.materials.get(name) or bpy.data.materials.new(name))


def curve_signature(path):
    return tuple((s.type, s.use_cyclic_u,
                  tuple(tuple(p.co) + (tuple(p.handle_left) + tuple(p.handle_right) if s.type == 'BEZIER' else ())
                        for p in (s.bezier_points if s.type == 'BEZIER' else s.points)))
                 for s in path.data.splines)


def curve_stamp(path):
    return hashlib.sha256(repr(curve_signature(path)).encode('utf-8')).hexdigest()


def surface_targets(path, settings):
    if settings.auto_surface:
        return [obj for obj in bpy.context.view_layer.objects
                if obj and obj.type == 'MESH' and obj.visible_get() and not obj.get('string_lights_generated')]
    target = settings.surface or (path.string_lights_surface if path else None)
    return [target] if target and target.type == 'MESH' else []


def surface_tree(target, depsgraph):
    targets = [target] if isinstance(target, bpy.types.Object) else target
    vertices, polygons = [], []
    for obj in targets:
        evaluated = obj.evaluated_get(depsgraph)
        mesh = evaluated.to_mesh()
        try:
            offset = len(vertices)
            vertices.extend(evaluated.matrix_world @ v.co for v in mesh.vertices)
            polygons.extend(tuple(offset + index for index in p.vertices) for p in mesh.polygons)
        finally:
            evaluated.to_mesh_clear()
    return BVHTree.FromPolygons(vertices, polygons)


def source_points(path):
    source = path.string_lights_source
    if source and path.get('sl_fitted_signature') == curve_stamp(path):
        temporary = bpy.data.objects.new('String Lights continuation scratch', source)
        temporary.matrix_world = path.matrix_world.copy()
        try:
            return path_points(temporary)
        finally:
            bpy.data.objects.remove(temporary)
    return path_points(path)


def set_stroke_points(path, points):
    if path.data.users > 1:
        path.data = path.data.copy()
    inverse = path.matrix_world.inverted_safe()
    path.data.splines.clear()
    spline = path.data.splines.new('POLY')
    spline.points.add(len(points) - 1)
    for point, co in zip(spline.points, points):
        point.co = (*(inverse @ co), 1)


def discard_preview(path):
    data, source = path.data, path.string_lights_source
    bpy.data.objects.remove(path, do_unlink=True)
    if data.users == 0:
        bpy.data.curves.remove(data)
    if source and source.users == 0:
        bpy.data.curves.remove(source)


def fit_surface(path, settings, depsgraph, tree=None):
    targets = surface_targets(path, settings)
    if not targets:
        prepare_path(path, settings)
        return None
    if tree is None:
        tree = surface_tree(targets, depsgraph)
    signature = curve_stamp(path)
    if path.string_lights_source is None or signature != path.get('sl_fitted_signature'):
        old = path.string_lights_source
        path.string_lights_source = path.data.copy()
        if old and old.users == 0:
            bpy.data.curves.remove(old)
    # Keep an unmodified source datablock so repeated live updates never shrink the stroke.
    data = path.string_lights_source.copy()
    temporary = bpy.data.objects.new('String Lights fitting scratch', data)
    temporary.matrix_world = path.matrix_world.copy()
    try:
        prepare_path(temporary, settings)
        points = path_points(temporary)
        cyclic = data.splines[0].use_cyclic_u
    finally:
        bpy.data.objects.remove(temporary)
        bpy.data.curves.remove(data)
    # Dense centerline projection, rather than shrinkwrapping a beveled tube flat.
    scale = max(abs(value) for value in path.matrix_world.to_scale())
    radius = settings.cable_radius * scale
    step = max(.001, min(.005, radius))
    clearance = radius + settings.surface_offset + step
    fitted = []
    for a, b in zip(points, points[1:]):
        count = max(1, math.ceil((b - a).length / step))
        if len(fitted) + count > 100000:
            raise ValueError('Cable is too long: use a smaller scene scale or shorter stroke')
        for i in range(count):
            point = a.lerp(b, i / count)
            location, normal, _, _ = tree.find_nearest(point)
            if location is None:
                raise ValueError('Surface has no faces')
            fitted.append(location + normal * clearance)
    if not cyclic:
        location, normal, _, _ = tree.find_nearest(points[-1])
        if location is None:
            raise ValueError('Surface has no faces')
        fitted.append(location + normal * clearance)
    inverse = path.matrix_world.inverted_safe()
    path.data.splines.clear()
    spline = path.data.splines.new('POLY')
    spline.points.add(len(fitted) - 1)
    for point, world in zip(spline.points, fitted):
        point.co = (* (inverse @ world), 1)
    spline.use_cyclic_u = cyclic
    path['sl_fitted_signature'] = curve_stamp(path)
    return tree


class SL_OT_build(bpy.types.Operator):
    bl_idname = 'string_lights.build'
    bl_label = 'Build / Update Lights'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and valid_path(context.active_object)

    def execute(self, context):
        path = context.active_object
        settings = context.scene.string_lights
        if path.data.users > 1:
            path.data = path.data.copy()
        if settings.surface:
            path.string_lights_surface = settings.surface
        try:
            tree = fit_surface(path, settings, context.evaluated_depsgraph_get())
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        context.view_layer.update()
        samples = list(spaced_points(path_points(path), settings.spacing, settings.limit))
        if not samples:
            self.report({'INFO'}, 'Cable is shorter than the bulb spacing; keeping cable only')
        # Scope rebuild cleanup to this cable, never to other objects in its collection.
        for obj in list(path.children):
            if obj.get('string_lights_generated'):
                data = obj.data
                bpy.data.objects.remove(obj, do_unlink=True)
                if data and data.users == 0:
                    if isinstance(data, bpy.types.Mesh):
                        bpy.data.meshes.remove(data)
                    elif isinstance(data, bpy.types.Light):
                        bpy.data.lights.remove(data)
        collection = path.users_collection[0] if path.users_collection else context.collection
        path.string_lights_output = None
        path.data.dimensions = '3D'
        path.data.bevel_depth = settings.cable_radius
        path.data.bevel_resolution = 3
        path.data.use_fill_caps = True
        ensure_materials(settings)
        if settings.cable_material:
            path.data.materials.clear()
            path.data.materials.append(settings.cable_material)
        socket = profile_mesh('String light socket', [(0, .19), (.24, .19), (.28, .16)])
        bulb = profile_mesh('String light bulb', [(.25, .13), (.35, .18), (.65, .16), (.9, .09), (1, .015)])
        for mesh, material in ((socket, settings.socket_material), (bulb, settings.bulb_material)):
            if material:
                mesh.materials.append(material)
        rng = random.Random(settings.seed)
        color_rng = random.Random(settings.seed + 7919)
        colors = [(1, .025, .012), (.025, 1, .06), (.025, .12, 1), (1, .45, .015), (.2, .75, 1)]
        inverse = path.matrix_world.inverted_safe()
        vertices, faces, material_indices, smooth_faces = [], [], [], []
        for i, (position, tangent) in enumerate(samples):
            # Project world up away from the cable; roll bulbs around its tangent.
            up = Vector((0, 0, 1))
            if tree:
                _, up, _, _ = tree.find_nearest(position)
            normal = up - tangent * up.dot(tangent)
            if normal.length < .01:
                normal = Vector((1, 0, 0))
            normal.normalize()
            angle = min(settings.rotation, math.radians(65)) if tree else settings.rotation
            normal = Quaternion(tangent, rng.uniform(-angle, angle)) @ normal
            rotation = normal.to_track_quat('Z', 'Y')
            size = settings.bulb_size * rng.uniform(.92, 1.08)
            if tree:
                contact, surface_normal, _, _ = tree.find_nearest(position)
                height = (position - contact).dot(surface_normal)
                position += surface_normal * max(0, size * .19 + .001 - height)
            for material_index, mesh in enumerate((socket, bulb)):
                offset = len(vertices)
                vertices.extend(inverse @ (position + rotation @ (v.co * size)) for v in mesh.vertices)
                faces.extend(tuple(offset + index for index in polygon.vertices) for polygon in mesh.polygons)
                material_indices.extend([material_index] * len(mesh.polygons))
                smooth_faces.extend(polygon.use_smooth for polygon in mesh.polygons)
            if settings.lights and not path.get('sl_mesh_only'):
                light = bpy.data.lights.new(f'Bulb glow {i + 1:03}', 'POINT')
                light.energy = settings.energy
                light.shadow_soft_size = settings.light_radius
                light.color = color_rng.choice(colors) if settings.colored else settings.light_color
                obj = bpy.data.objects.new(light.name, light)
                collection.objects.link(obj)
                obj['string_lights_generated'] = True
                obj.location = position + normal * size * .72
                obj.parent = path
                obj.matrix_parent_inverse = inverse
        combined = bpy.data.meshes.new('String Lights Bulbs')
        combined.from_pydata(vertices, [], faces)
        combined.materials.append(settings.socket_material)
        combined.materials.append(settings.bulb_material)
        for polygon, material_index, smooth in zip(combined.polygons, material_indices, smooth_faces):
            polygon.material_index = material_index
            polygon.use_smooth = smooth
        combined.update()
        obj = bpy.data.objects.new('String Lights Bulbs', combined)
        collection.objects.link(obj)
        obj.parent = path
        obj['string_lights_generated'] = True
        bpy.data.meshes.remove(socket)
        bpy.data.meshes.remove(bulb)
        path['sl_managed'] = True
        LIVE_SIGNATURES[path.as_pointer()] = live_signature(path, settings)
        self.report({'INFO'}, f'Created {len(samples)} bulbs. Assign your materials in the panel.')
        return {'FINISHED'}


def independent_meshes(context, path):
    context.view_layer.update()
    mesh = bpy.data.meshes.new_from_object(path.evaluated_get(context.evaluated_depsgraph_get()))
    mesh.name = 'String Lights Cable Mesh'
    cable = bpy.data.objects.new('String Lights Cable', mesh)
    cable.matrix_world = path.matrix_world.copy()
    cable['string_lights_generated'] = True
    for collection in path.users_collection:
        collection.objects.link(cable)
    for child in list(path.children):
        world = child.matrix_world.copy()
        child.parent = None
        child.matrix_world = world
    data, source = path.data, path.string_lights_source
    LIVE_SIGNATURES.pop(path.as_pointer(), None)
    bpy.data.objects.remove(path, do_unlink=True)
    if data.users == 0:
        bpy.data.curves.remove(data)
    if source and source.users == 0:
        bpy.data.curves.remove(source)
    bpy.ops.object.select_all(action='DESELECT')
    cable.select_set(True)
    context.view_layer.objects.active = cable
    return cable


class SL_OT_mesh_build(bpy.types.Operator):
    bl_idname = 'string_lights.build_meshes'
    bl_label = 'Finish'
    bl_description = 'Turn the selected curve into two independent meshes with no parenting or live link'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and valid_path(context.active_object)

    def execute(self, context):
        settings = context.scene.string_lights
        saved_lights = settings.lights
        try:
            settings.lights = False
            if bpy.ops.string_lights.build() != {'FINISHED'}:
                return {'CANCELLED'}
            independent_meshes(context, context.active_object)
        finally:
            settings.lights = saved_lights
        self.report({'INFO'}, 'Created independent cable and bulb meshes')
        return {'FINISHED'}


class SL_OT_draw(bpy.types.Operator):
    bl_idname = 'string_lights.draw'
    bl_label = 'Draw String Lights'
    bl_description = 'Drag to draw, release to keep an editable cable, then click Finish to convert to meshes'
    bl_options = {'REGISTER', 'UNDO'}
    continue_existing: BoolProperty(default=False, options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return context.area and context.area.type == 'VIEW_3D' and context.mode == 'OBJECT'

    def invoke(self, context, event):
        global DRAWING
        if UPDATING:
            self.report({'WARNING'}, 'Wait for the add-on update to finish')
            return {'CANCELLED'}
        self.original_path = context.active_object if self.continue_existing else None
        if self.continue_existing and (not valid_path(self.original_path) or self.original_path.data.splines[0].use_cyclic_u):
            self.report({'WARNING'}, 'Select an open cable curve to continue')
            return {'CANCELLED'}
        DRAWING = True
        self.points = source_points(self.original_path) if self.original_path else []
        if self.original_path and context.scene.string_lights.continue_end == 'START':
            self.points.reverse()
        self.initial_count = len(self.points)
        self.path = None
        self.drawing = False
        self.target = context.scene.string_lights.surface or (self.original_path.string_lights_surface if self.original_path else None)
        targets = surface_targets(self.original_path, context.scene.string_lights)
        self.hit_tree = surface_tree(targets, context.evaluated_depsgraph_get()) if targets else None
        self.last_sample = 0
        self.region = next((r for r in context.area.regions if r.type == 'WINDOW'), None)
        if not self.region:
            DRAWING = False
            return {'CANCELLED'}
        context.window_manager.modal_handler_add(self)
        self.handle = bpy.types.SpaceView3D.draw_handler_add(self.preview, (), 'WINDOW', 'POST_VIEW')
        context.area.header_text_set('String Lights: drag LMB to draw • release to build • Esc to cancel')
        return {'RUNNING_MODAL'}

    def preview(self):
        if len(self.points) < 2:
            return
        shader = gpu.shader.from_builtin('UNIFORM_COLOR')
        batch = batch_for_shader(shader, 'LINE_STRIP', {'pos': self.points})
        shader.bind()
        shader.uniform_float('color', (1.0, 0.65, 0.12, 1.0))
        batch.draw(shader)

    def sample(self, context, event):
        if event.type == 'MOUSEMOVE' and time.monotonic() - self.last_sample < .05:
            return
        self.last_sample = time.monotonic()
        xy = (event.mouse_x - self.region.x, event.mouse_y - self.region.y)
        if not (0 <= xy[0] < self.region.width and 0 <= xy[1] < self.region.height):
            return
        rv3d = context.space_data.region_3d
        origin = view3d_utils.region_2d_to_origin_3d(self.region, rv3d, xy)
        direction = view3d_utils.region_2d_to_vector_3d(self.region, rv3d, xy)
        depsgraph = context.evaluated_depsgraph_get()
        if self.hit_tree:
            position, normal, _, _ = self.hit_tree.ray_cast(origin, direction)
            hit = position is not None
            if not hit:
                return
        else:
            hit, position, normal, _, obj, _ = context.scene.ray_cast(depsgraph, origin, direction)
            if hit and obj.type == 'MESH' and not obj.get('string_lights_generated'):
                self.target = obj.original
            elif hit:
                return
        if not hit:
            normal = Vector((0, 0, 1))
            position = intersect_line_plane(origin, origin + direction, context.scene.cursor.location, normal)
            if position is None or (position - origin).dot(direction) < 0:
                return
        position += normal * (context.scene.string_lights.surface_offset + context.scene.string_lights.cable_radius)
        if self.points and (position - self.points[-1]).length < max(.005, context.scene.string_lights.spacing / 5):
            return
        self.points.append(position.copy())
        context.area.tag_redraw()
        if self.path is None:
            data = bpy.data.curves.new('Drawn cable', 'CURVE')
            data.dimensions = '3D'
            data.bevel_depth = context.scene.string_lights.cable_radius
            data.bevel_resolution = 3
            data.splines.new('POLY')
            self.path = bpy.data.objects.new('String Lights Cable', data)
            context.collection.objects.link(self.path)
            # Bound strokes ray-cast only their target, so the preview stays visible.
            self.path.hide_set(False)
            self.path.string_lights_surface = self.target
        self.path.string_lights_surface = self.target
        set_stroke_points(self.path, self.points)
        if len(self.points) > 1:
            fit_surface(self.path, context.scene.string_lights, depsgraph, self.hit_tree)
        context.area.header_text_set(f'String Lights: {len(self.points)} points • release to build • Esc cancels')

    def modal(self, context, event):
        try:
            return self.handle_event(context, event)
        except (ValueError, RuntimeError, ReferenceError) as error:
            self.report({'ERROR'}, str(error))
            return self.finish(context, cancel=True)

    def handle_event(self, context, event):
        if event.type in {'ESC', 'RIGHTMOUSE'}:
            return self.finish(context, cancel=True)
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            self.drawing = True
            self.sample(context, event)
        elif event.type == 'MOUSEMOVE' and self.drawing:
            self.sample(context, event)
        elif event.type == 'LEFTMOUSE' and event.value == 'RELEASE' and self.drawing:
            self.sample(context, event)
            return self.finish(context, cancel=len(self.points) < 2 or len(self.points) == self.initial_count)
        elif not self.drawing and event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            return {'PASS_THROUGH'}
        return {'RUNNING_MODAL'}

    def finish(self, context, cancel=False):
        global DRAWING
        DRAWING = False
        bpy.types.SpaceView3D.draw_handler_remove(self.handle, 'WINDOW')
        context.area.tag_redraw()
        context.area.header_text_set(None)
        if cancel:
            if self.path:
                discard_preview(self.path)
            return {'CANCELLED'}
        if self.original_path:
            discard_preview(self.path)
            self.path = self.original_path
            set_stroke_points(self.path, self.points)
        bpy.ops.object.select_all(action='DESELECT')
        self.path.hide_set(False)
        self.path.select_set(True)
        context.view_layer.objects.active = self.path
        self.path['sl_mesh_only'] = True
        bpy.ops.string_lights.build()
        self.report({'INFO'}, 'Cable ready. Click Finish to create independent meshes.')
        return {'FINISHED'}


class SL_PT_panel(bpy.types.Panel):
    bl_label = 'String Lights Brush'
    bl_idname = 'SL_PT_panel'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'String Lights'

    def draw(self, context):
        layout = self.layout
        settings = context.scene.string_lights
        layout.operator('string_lights.draw', icon='GREASEPENCIL')
        row = layout.row()
        row.enabled = bool(valid_path(context.active_object) and not context.active_object.data.splines[0].use_cyclic_u)
        row.operator('string_lights.draw', text='Continue Drawing', icon='CURVE_PATH').continue_existing = True
        layout.operator('string_lights.build_meshes', text='Finish', icon='CHECKMARK')
        layout.label(text='Release to pause. Finish creates meshes.')
        layout.prop(settings, 'auto_surface')
        if not settings.auto_surface:
            layout.prop(settings, 'surface')
        for prop in ('auto_close', 'close_distance', 'smooth', 'smooth_passes', 'spacing', 'cable_radius', 'bulb_size', 'rotation', 'seed', 'limit', 'surface_offset'):
            layout.prop(settings, prop)
        layout.label(text='Your materials')
        for prop in ('cable_material', 'socket_material', 'bulb_material'):
            layout.prop(settings, prop)
        layout.operator('string_lights.reset', icon='LOOP_BACK')
        layout.separator()
        layout.prop(settings, 'repository')
        layout.operator('string_lights.repository', icon='URL')
        layout.operator('string_lights.check_update', icon='FILE_REFRESH')
        layout.label(text=settings.update_status)


def repository_slug(value):
    match = re.fullmatch(r'https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?', value.strip())
    if not match or any(part in {'.', '..'} for part in match.groups()):
        raise ValueError('Enter https://github.com/owner/repository')
    return '/'.join(match.groups())


class SL_OT_reset(bpy.types.Operator):
    bl_idname = 'string_lights.reset'
    bl_label = 'Reset Settings'
    bl_description = 'Reset brush and lighting controls; keep your materials, repository, and existing objects'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = context.scene.string_lights
        for prop in SLSettings.__annotations__:
            if prop not in {'cable_material', 'socket_material', 'bulb_material', 'repository', 'update_status'}:
                settings.property_unset(prop)
        return {'FINISHED'}


class SL_OT_repository(bpy.types.Operator):
    bl_idname = 'string_lights.repository'
    bl_label = 'Open GitHub Repository'

    def execute(self, context):
        try:
            slug = repository_slug(context.scene.string_lights.repository)
        except ValueError as error:
            self.report({'WARNING'}, str(error))
            return {'CANCELLED'}
        bpy.ops.wm.url_open(url='https://github.com/' + slug)
        return {'FINISHED'}


def fetch_release(slug, results):
    # Worker uses no Blender data. Network access happens only on a button click.
    try:
        package = updater.download_update(slug, bl_info['version'], BLENDER_VERSION)
        results.put((package, 'Installed version is up to date' if package is None else 'Installing update...'))
        return
    except urllib.error.HTTPError as error:
        message = ('No published release found; pushing code alone is not a release' if error.code == 404
                   else 'GitHub request failed: HTTP ' + str(error.code))
    except ValueError as error:
        message = str(error)
    except Exception:
        message = 'Update check failed; check your connection'
    results.put((None, message))


def reload_package(package):
    """Main-thread callback after the updater operator has left its modal loop."""
    global UPDATING
    module = sys.modules[__name__]
    # Preserve ID references and controls while unregister replaces RNA definitions.
    scene_values = []
    for scene in bpy.data.scenes:
        settings = scene.string_lights
        values = {name: tuple(getattr(settings, name)) if getattr(settings.bl_rna.properties[name], 'is_array', False)
                  else getattr(settings, name) for name in SLSettings.__annotations__}
        scene_values.append((scene, values))
    pointers = ('string_lights_source', 'string_lights_surface', 'string_lights_output')
    object_values = [(obj, {name: getattr(obj, name) for name in pointers}) for obj in bpy.data.objects]
    transaction = None
    status = ''
    try:
        transaction = updater.install_files(Path(__file__).parent, package['files'])
        unregister()
        importlib.invalidate_caches()
        importlib.reload(updater)
        importlib.reload(module)
        module.register()
        status = 'Updated and reloaded: ' + '.'.join(map(str, package['version']))
    except Exception as error:
        # Clean any partial registration, restore disk, then re-enable the old version.
        try:
            module.unregister()
            if transaction:
                updater.rollback(transaction)
                transaction = None
            importlib.invalidate_caches()
            importlib.reload(updater)
            importlib.reload(module)
            module.register()
            status = 'Update rolled back: ' + str(error)
        except Exception as rollback_error:
            status = 'Reload failed; restart Blender: ' + str(rollback_error)
    finally:
        for scene, values in scene_values:
            if hasattr(scene, 'string_lights'):
                for name, value in values.items():
                    if hasattr(scene.string_lights, name):
                        setattr(scene.string_lights, name, value)
                scene.string_lights.update_status = status
        for obj, values in object_values:
            for name, value in values.items():
                if hasattr(obj, name):
                    setattr(obj, name, value)
        module.UPDATING = False
        if transaction:
            updater.finish_install(transaction)
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                area.tag_redraw()
        print('String Lights:', status)
    return None


class SL_OT_check_update(bpy.types.Operator):
    bl_idname = 'string_lights.check_update'
    bl_label = 'Check & Install Update'
    bl_description = 'Download a newer GitHub release and reload the add-on, keeping scene settings'

    @classmethod
    def poll(cls, context):
        return not UPDATING and not DRAWING and context.mode == 'OBJECT'

    def execute(self, context):
        global UPDATING
        try:
            slug = repository_slug(context.scene.string_lights.repository)
        except ValueError as error:
            self.report({'WARNING'}, str(error))
            return {'CANCELLED'}
        if hasattr(bpy.app, 'online_access') and not bpy.app.online_access:
            self.report({'WARNING'}, 'Enable online access in Blender Preferences to check releases')
            return {'CANCELLED'}
        self.settings = context.scene.string_lights
        self.results = queue.Queue()
        UPDATING = True
        self.settings.update_status = 'Checking GitHub and downloading any newer release...'
        threading.Thread(target=fetch_release, args=(slug, self.results), daemon=True).start()
        self.timer = context.window_manager.event_timer_add(.25, window=context.window)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        global UPDATING
        if event.type == 'ESC':
            context.window_manager.event_timer_remove(self.timer)
            self.settings.update_status = 'Update check canceled'
            UPDATING = False
            return {'CANCELLED'}
        if event.type == 'TIMER':
            try:
                package, message = self.results.get_nowait()
            except queue.Empty:
                return {'PASS_THROUGH'}
            context.window_manager.event_timer_remove(self.timer)
            self.settings.update_status = message
            if package:
                bpy.app.timers.register(lambda: reload_package(package), first_interval=.1)
            else:
                UPDATING = False
            self.report({'INFO'}, message)
            if context.area:
                context.area.tag_redraw()
            return {'FINISHED'}
        return {'PASS_THROUGH'}


CLASSES = (SLSettings, SL_OT_build, SL_OT_mesh_build, SL_OT_draw, SL_OT_reset, SL_OT_repository, SL_OT_check_update, SL_PT_panel)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.string_lights = PointerProperty(type=SLSettings)
    bpy.types.Object.string_lights_output = PointerProperty(type=bpy.types.Collection)
    bpy.types.Object.string_lights_surface = PointerProperty(type=bpy.types.Object)
    bpy.types.Object.string_lights_source = PointerProperty(type=bpy.types.Curve)
    bpy.app.timers.register(live_tick, first_interval=.3, persistent=True)
    bpy.app.handlers.depsgraph_update_post.append(surface_changed)


def unregister():
    global DRAWING
    DRAWING = False
    if bpy.app.timers.is_registered(live_tick):
        bpy.app.timers.unregister(live_tick)
    LIVE_SIGNATURES.clear()
    SURFACE_REVISIONS.clear()
    if surface_changed in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(surface_changed)
    for owner, name in ((bpy.types.Object, 'string_lights_source'), (bpy.types.Object, 'string_lights_surface'),
                        (bpy.types.Object, 'string_lights_output'), (bpy.types.Scene, 'string_lights')):
        if hasattr(owner, name):
            delattr(owner, name)
    for cls in reversed(CLASSES):
        if cls.is_registered:
            bpy.utils.unregister_class(cls)


if __name__ == '__main__':
    register()
