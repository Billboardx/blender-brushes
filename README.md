# String Lights Brush

Blender 4.2+ add-on, version 1.5.0. Draw a string of decorative bulbs across surfaces, then click **Finish** to get two independent mesh objects:

- **String Lights Cable**: a mesh cable.
- **String Lights Bulbs**: one mesh containing all bulbs and sockets.

There is no parenting, shared mesh data, live connection, hidden control curve, or point-light object in the finished result. Move, edit, or delete either mesh independently. Materials named Cable, Sockets, and Bulbs are provided with their default settings unchanged.

## Install or update

Download `string_lights_brush.zip` from the [latest release](https://github.com/Billboardx/blender-brushes/releases/latest). In Blender, open **Preferences → Add-ons → Install from Disk**, select the ZIP, and enable **String Lights Brush**.

If you already have v1.3.0 or newer, **Check & Install Update** downloads a newer release and reloads the add-on. Blender online access must be enabled. Settings and materials are preserved; failed reloads restore the previous package. Existing objects in saved scenes are not automatically converted.

## Use

1. Press **N** in the 3D Viewport and open **String Lights**.
2. Adjust bulb spacing, size, rotation, cable thickness, and smoothing before drawing.
3. Click **Draw String Lights**, drag across surfaces, and release to keep an editable cable with bulb previews. Escape or right-click cancels the current stroke.
4. Adjust the cable/settings or select **Continue Drawing** to extend the open cable.
5. Click **Finish** to convert the cable to a mesh and detach the bulb mesh.

Objects stay in the cable's existing collection (the active collection when drawing starts). The add-on creates no new collection. Rebuilding one cable does not remove other objects in that collection.

**Auto-detect all surfaces** uses visible mesh objects and ignores generated string-light geometry. Disable it to pick one **Surface**. With no mesh targets, drawing uses the horizontal plane at the 3D cursor. Nearby endpoints can close automatically using **Join nearby ends**.

To convert an older cable or an existing single-spline Poly/Bezier curve, select it and choose **Finish**. Its generated bulbs are rebuilt and detached. Finished meshes are edited using Blender's normal mesh tools; brush settings no longer affect them.

Assign or edit the named materials normally. The combined bulb mesh has separate socket and bulb material slots. Use your own emission shader if you want luminous bulbs.

## Limits

Surface fitting uses visible mesh objects, not collection instances. Normals should point outward. Closely overlapping surfaces and narrow corners may require smaller bulbs or less rotation. Gaps are connected with straight segments, not simulated sagging wire. Maximum bulbs caps geometry generation.

## Validation

- `python tests/test_updates.py`: release and package validation.
- `blender --background --factory-startup --python tests/blender_mesh_output.py`: two independent meshes, transform/material preservation, and no live coupling.
- `blender --background --factory-startup --python tests/blender_smoke.py`: internal surface-fitting regression checks.
- `blender --background --factory-startup --python tests/blender_reload.py`: in-process update reload and rollback.

Publish future versions as GitHub releases with matching `vMAJOR.MINOR.PATCH` tags and a `string_lights_brush.zip` asset. Pushing code alone does not publish an update.
