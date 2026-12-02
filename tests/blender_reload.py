"""Exercise real in-process add-on reload in a disposable installation."""
import sys
import shutil
import tempfile
from pathlib import Path
import bpy

ROOT = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix='sl-reload-test-') as temporary:
    package_dir = Path(temporary) / 'string_lights_brush'
    shutil.copytree(ROOT / 'string_lights_brush', package_dir, ignore=shutil.ignore_patterns('__pycache__'))
    sys.path.insert(0, temporary)
    import string_lights_brush as addon
    addon.register()
    bpy.context.scene.string_lights.spacing = .42
    bpy.context.scene.string_lights.light_color = (.1, .2, .3)
    material = bpy.data.materials.new('Reload preserved material')
    bpy.context.scene.string_lights.bulb_material = material
    data = bpy.data.curves.new('Preserved cable', 'CURVE')
    data.splines.new('POLY').points.add(1)
    obj = bpy.data.objects.new('Preserved cable', data)
    bpy.context.collection.objects.link(obj)
    obj.string_lights_source = data.copy()
    source = obj.string_lights_source
    files = {p.name: p.read_bytes() for p in package_dir.glob('*.py')}
    previous_version = addon.bl_info['version']
    next_version = (*previous_version[:2], previous_version[2] + 1)
    files['__init__.py'] = files['__init__.py'].replace(
        ('"version": ' + repr(previous_version)).encode(), ('"version": ' + repr(next_version)).encode(), 1)
    addon.reload_package({'files': files, 'version': next_version})
    assert addon.bl_info['version'] == next_version
    assert abs(bpy.context.scene.string_lights.spacing - .42) < 1e-6
    assert bpy.context.scene.string_lights.bulb_material == material
    assert obj.string_lights_source == source
    assert 'Updated and reloaded' in bpy.context.scene.string_lights.update_status
    assert bpy.app.timers.is_registered(addon.live_tick)
    assert sum(handler.__name__ == 'surface_changed' for handler in bpy.app.handlers.depsgraph_update_post) == 1
    files['__init__.py'] += b'\nraise RuntimeError("Simulated incompatible update")\n'
    addon.reload_package({'files': files, 'version': (*next_version[:2], next_version[2] + 1)})
    assert 'rolled back' in bpy.context.scene.string_lights.update_status
    assert addon.bl_info['version'] == next_version
    assert obj.string_lights_source == source
    assert abs(bpy.context.scene.string_lights.spacing - .42) < 1e-6
    addon.unregister()
print('PASS: update reload, settings/material/source preservation, failed-update rollback')
