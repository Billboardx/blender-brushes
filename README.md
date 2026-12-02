# String Lights Brush

Blender 4.2+ add-on inspired by small decorative string lights. Version 1.3.0 draws smooth cables across automatically detected mesh surfaces. Each string has one cable curve object and one combined bulb/socket mesh object. Optional point lights add illumination.

## Multiple surfaces, continuation, and updates in 1.3.0

- **Auto-detect all surfaces** is on by default. Draw across visible mesh objects without joining them or choosing a target. Hidden meshes and generated bulbs are excluded. Turn this off to constrain drawing to a single **Surface**.
- Release the mouse to stop. Later, select the cable curve, choose **Continue from: Start / End**, and click **Continue Selected Cable**. Drag onward from that endpoint and release to append to the same cable and bulb object. Escape/right-click discards only the continuation preview. Closed loops cannot be extended until opened in Edit Mode. Continuation uses the saved source, including after saving and reopening the blend file.
- **Check & Install Update** checks the latest published stable GitHub release, downloads a newer `string_lights_brush.zip`, validates it, and reloads the add-on in Blender. Scene controls, material selections, cable geometry, and source references are preserved. A failed reload restores the previous installed package. Blender online access and a writable add-on installation directory are required. Escape cancels a pending download before installation.
- Install v1.3.0 manually once if upgrading from 1.2.0 or earlier: the old checker cannot install code. Subsequent versions can use the new button. No automatic background update checks occur.
- Maintainers must publish a GitHub release with a `vMAJOR.MINOR.PATCH` tag and attach `string_lights_brush.zip`. Its `bl_info` version must match the tag. A code push alone is not a release; the updater now explains that case.

## Live surface fitting in 1.2.0

- The visible cable updates as you draw; releasing adds the bulbs. With automatic detection enabled, all visible mesh surfaces participate. With no mesh targets, drawing uses the horizontal plane at the 3D cursor.
- For older cables, select the cable and click **Build / Update Lights** with automatic detection enabled, or disable it and choose a supporting mesh in **Surface**.
- **Live update** refreshes the active managed cable every 0.3 seconds when settings, its path, its transform, or its target change. Curve edits are applied on returning to Object Mode; rebuilding during Edit Mode is intentionally avoided. Select the cable object, rather than its bulb mesh, to adjust it live.
- Smoothing happens before dense surface projection. Cable centerlines include tube-radius clearance so they do not merely sit halfway inside the surface. Bound paths become dense Poly curves; a separate source curve datablock (not an extra scene object) preserves the original stroke for stable rebuilds.
- Bulbs use target surface normals instead of world-up. Their tilt is limited to 65 degrees on bound surfaces, with socket clearance. This fixes the common buried bulbs on vertical faces. Very thin, concave, or closely overlapping surfaces may still require less tilt or smaller bulbs; this is not a full collision simulation.
- Nearest-surface fitting can jump across gaps or between closely spaced faces; gaps are connected by straight segments, not simulated sagging wire. Meshes should have outward-facing normals. Small clearance around sharp corners is intentional. Automatic detection uses visible mesh objects, not collection instances.
- Global brush settings affect the selected cable. Turn off **Live update** to apply changes only with the build button. Generated bulb mesh edits are replaced on rebuild.

## New controls in 1.1.0

- **Join nearby ends / Join distance:** automatically close paths with at least three points when their endpoints are close enough. Existing closed paths stay closed; open them in curve Edit Mode if desired.
- **Smooth cable / Stroke smoothing:** use Bezier interpolation and smoothing passes to reduce stroke jitter while preserving open endpoints. Bound cables are then resampled and projected onto the surface; their original source is retained for live smoothing changes. Unbound existing Bezier handles are preserved.
- **Add real lights:** off by default for just two objects per string. Enable and rebuild for point lights. Disable **Random light colors** to select **Custom light color**. Real lights must remain separate Blender light objects.
- **Reset Settings:** restore brush/light defaults while keeping material selections, the repository URL, and existing objects. Rebuild to apply the defaults.
- **GitHub repository:** defaults to [Billboardx/blender-brushes](https://github.com/Billboardx/blender-brushes). **Open GitHub Repository** opens it; **Check & Install Update** installs newer published releases and reloads the add-on.
- Default materials named **String Lights - Cable**, **String Lights - Sockets**, and **String Lights - Bulbs** are created and assigned when needed. Their default shader/color settings are untouched; existing materials with these names are reused without alteration.

## Install

1. Download `string_lights_brush.zip` from the [latest release](https://github.com/Billboardx/blender-brushes/releases/latest).
2. In Blender, open **Edit → Preferences → Add-ons → dropdown menu → Install from Disk** and select the ZIP. Enable **String Lights Brush** if needed.
3. In the 3D Viewport press **N** and open **String Lights**.

## Use

Choose your settings, click **Draw String Lights**, move into the viewport, and drag the left mouse button across your surface. Release to build; Escape or right-click cancels. An orange line previews the stroke. Orbit before drawing if needed. A meter-scale scene works best: default bulbs are 3.5 cm long, 18 cm apart.

Alternatively, select an existing curve with exactly one Poly or Bezier spline, then choose **Build / Update Lights**. Edit the cable in Edit Mode and return to Object Mode for live redistribution, or rebuild manually with live updates disabled. NURBS and multiple splines are not supported. Curves with modifiers should be converted to a supported path first; distribution uses the original spline.

Edit the named default materials or select your own in the Cable, Sockets, and Bulbs fields, then rebuild. The combined mesh has separate socket and bulb material slots. Use a glass or translucent bulb material with a little emission for a luminous visible bulb. Actual illumination comes from optional point lights. Light colors are independent of geometry and materials. Object Info Random now varies per combined string, not per bulb.

Use Rendered shading with Eevee or Cycles to see actual illumination. For a glow halo like the reference, add a compositor Glare node using Fog Glow. The result depends on materials, exposure, nearby surfaces, and rendering settings.

## Behavior and limits

- Settings are scene-wide; select a cable and rebuild to apply them to that string.
- Generated bulbs and lights are parented to the cable and placed in its own output collection. Rebuild replaces generated objects, so assign materials through the panel and make shape changes to the cable.
- Combined bulb/socket geometry keeps object counts small. Hundreds of actual lights can still be expensive; disable them for large scenes or lower Maximum bulbs. Generation stops at that cap.
- Surface clearance adds a small gap beyond cable-radius clearance. Bound bulbs orient away from the surface, but nearby unrelated geometry can still intersect; reduce rotation or bulb size as needed. This is an artistic scattering tool, not cable physics.
- The cable is a single beveled curve with attached sockets. Plug, wall adapter, twisted wire pairs, and simulation are not included.
- Do not duplicate an existing generated string to make a separate editable string: duplicated cables can share the output collection reference. Draw a new cable instead.

## Validation

Run isolated updater tests with `python tests/test_updates.py`. Run geometry/live-update integration checks with `blender --background --factory-startup --python tests/blender_smoke.py`. Run actual in-process reload and rollback tests with `blender --background --factory-startup --python tests/blender_reload.py`. Tests cover cube/sphere clearance, crossing separate cubes, continuation data, cancellation preservation, live controls, package validation, reload, and rollback. Interactive mouse drawing still requires a viewport check.
