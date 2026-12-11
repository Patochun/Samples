"""Run with Blender 5.3: blender --background --factory-startup --python-exit-code 1 --python this_file.

Optional: set INK_RENDER_DIR to an existing folder to keep the check renders.
"""

import os
import runpy
import tempfile

import bpy


script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "Ink_Splatter_GN.py")
api = runpy.run_path(script)
if "Cube" in bpy.data.objects:
    bpy.data.objects.remove(bpy.data.objects["Cube"])
host = api["main"]()
scene = bpy.context.scene
modifier = host.modifiers[-1]
group = modifier.node_group
inputs = {item.name: item.identifier for item in group.interface.items_tree
          if item.item_type == "SOCKET" and item.in_out == "INPUT"}


def setting(name, value):
    getattr(modifier.properties.inputs, inputs[name]).value = value
    host.update_tag()


def instances(frame):
    scene.frame_set(frame)
    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    found = []
    for item in depsgraph.object_instances:
        if item.is_instance and item.parent and item.parent.original == host:
            found.append((item.matrix_world.translation.copy(),
                          item.matrix_world.to_scale().x))
    return found


def instance_attributes(frame):
    scene.frame_set(frame)
    bpy.context.view_layer.update()
    evaluated = host.evaluated_get(bpy.context.evaluated_depsgraph_get())
    geometry_set = evaluated.evaluated_geometry()
    cloud = geometry_set.instances_pointcloud()
    result = {}
    for name, attribute in cloud.attributes.items():
        if attribute.data_type == "FLOAT_VECTOR":
            result[name] = [tuple(item.vector) for item in attribute.data]
        elif attribute.data_type == "FLOAT_COLOR":
            result[name] = [tuple(item.color) for item in attribute.data]
        elif hasattr(attribute.data[0] if len(attribute.data) else None, "value"):
            result[name] = [item.value for item in attribute.data]
    return result


# --- English settings ------------------------------------------------------
assert modifier.name == "Ink Splatter" and group.name.startswith("Ink Splatter")
assert all(name.isascii() and name[0].isupper() for name in inputs), sorted(inputs)

# --- Timing ---------------------------------------------------------------
setting("Splat Count", 5)
setting("Start Frame", 1.0)
setting("Interval", 10.0)
setting("Irregularity", 0.0)

assert len(instances(0)) == 0, "no blot before the start frame"
assert len(instances(1)) == 1, "the first blot appears with a zero radius"
assert len(instances(2)) == 1
assert len(instances(12)) == 2
assert len(instances(100)) == 5

# Random values stay stable when other blots appear.
early = instances(12)
late = instances(100)
for position, scale in early:
    assert any((position - other).length < 1e-5 and abs(scale - other_scale) < 1e-5
               for other, other_scale in late), "a blot moved or changed size"

# The seed changes the random values.
before = sorted(round(p.x, 4) for p, _ in instances(100))
setting("Seed", 7)
after = sorted(round(p.x, 4) for p, _ in instances(100))
assert before != after
setting("Seed", 0)

# --- Attributes read by the material -------------------------------------
attributes = instance_attributes(100)
expected = ["ink_warp", "ink_spikes", "ink_drops", "ink_capillarity", "ink_color"]
for k in range(api["NEIGHBOURS"] + 1):
    expected += [f"ink_{k}_a", f"ink_{k}_b", f"ink_{k}_w"]
for name in expected:
    assert name in attributes, name
assert all(abs(b[1] - api["MAX_RADIUS"]) < 1e-5 for b in attributes["ink_0_b"])

# --- Neighbours: the closest by gap between outlines ----------------------
setting("Splat Count", 9)
attributes = instance_attributes(200)
centres = [a[:2] for a in attributes["ink_0_a"]]
reach = attributes["ink_reach"]
for me, (x, y) in enumerate(centres):
    gaps = sorted(
        (((x - ox) ** 2 + (y - oy) ** 2) ** 0.5 - reach[me] - reach[other], other)
        for other, (ox, oy) in enumerate(centres) if other != me)
    for k in range(api["NEIGHBOURS"]):
        found = attributes[f"ink_{k + 1}_a"][me][:2]
        wanted = centres[gaps[k][1]]
        assert abs(found[0] - wanted[0]) < 1e-4 and abs(found[1] - wanted[1]) < 1e-4, (
            f"blot {me}: wrong neighbour {k + 1}")

# Fewer blots than neighbours: missing neighbours have a zero radius.
setting("Splat Count", 2)
attributes = instance_attributes(200)
assert all(b[1] > 0.0 for b in attributes["ink_1_b"])
assert all(b[1] == 0.0 for b in attributes["ink_2_b"])
assert all(b[1] == 0.0 for b in attributes["ink_3_b"])

# --- Renders: capillarity, and identical Eevee / Cycles -------------------
setting("Splat Count", 12)
render_dir = os.environ.get("INK_RENDER_DIR") or tempfile.mkdtemp()
scene.render.resolution_x = 320
scene.render.resolution_y = 180
scene.cycles.samples = 32
scene.cycles.device = "CPU"


def render(engine, frame, name):
    scene.render.engine = engine
    scene.frame_set(frame)
    scene.render.filepath = os.path.join(render_dir, name + ".png")
    bpy.ops.render.render(write_still=True)
    image = bpy.data.images.load(scene.render.filepath, check_existing=False)
    pixels = list(image.pixels)
    bpy.data.images.remove(image)
    return [0.2126 * pixels[i] + 0.7152 * pixels[i + 1] + 0.0722 * pixels[i + 2]
            for i in range(0, len(pixels), 4)]


def ink(luminance):
    return [value < 0.3 for value in luminance]


eevee = render("BLENDER_EEVEE", 120, "test_eevee_120")
cycles = render("CYCLES", 120, "test_cycles_120")
eevee_ink, cycles_ink = ink(eevee), ink(cycles)
union = sum(a or b for a, b in zip(eevee_ink, cycles_ink))
overlap = sum(a and b for a, b in zip(eevee_ink, cycles_ink)) / union
difference = sum(abs(a - b) for a, b in zip(eevee, cycles)) / len(eevee)
print(f"Eevee / Cycles: ink overlap {overlap:.4f}, "
      f"mean difference {difference:.4f}")
assert overlap > 0.98, "blots differ in shape between Eevee and Cycles"
assert difference < 0.03, "Eevee and Cycles give different colours"

setting("Capillarity", 0.0)
separate = sum(ink(render("BLENDER_EEVEE", 120, "test_no_capillarity")))
setting("Capillarity", 0.6)
merged = sum(ink(render("BLENDER_EEVEE", 120, "test_capillarity")))
print(f"Ink pixels: {separate} without capillarity, {merged} with")
assert merged > separate, "capillarity must join nearby blots"

# --- Scene: a single area light above; black background -------------------
names = {obj.name for obj in scene.objects if obj.get(api["GENERATED_TAG"])}
assert names == {"Ink Splatter", "Paper", "Ink Camera", "Ink Light"}, names
lights = [obj for obj in scene.objects if obj.type == "LIGHT" and not obj.hide_render]
assert [obj.name for obj in lights] == ["Ink Light"], lights
light = lights[0]
assert light.data.type == "AREA"
assert light.location.z > 0.0 and light.matrix_world.to_3x3().col[2].z > 0.999, (
    "the light must be above the paper and face down")
background = scene.world.node_tree.nodes["Background"]
assert background.inputs["Strength"].default_value == 0.0

paper = render("BLENDER_EEVEE", 0, "test_paper")
centre = paper[(scene.render.resolution_y // 2) * scene.render.resolution_x
               + scene.render.resolution_x // 2]
corner = paper[2 * scene.render.resolution_x + 2]
print(f"Paper: luminance {centre:.3f} at the centre, {corner:.3f} in the corner")
assert 0.8 < centre < 0.95, "the paper must be bright without clipping"
assert corner > 0.9 * centre, "the lighting must be even"

# A .blend made by the former version (French names) is reused, not duplicated.
light.name = "Lumiere encre"
light[api["GENERATED_TAG"]] = "Lumiere encre"
api["main"]()
assert "Lumiere encre" not in bpy.data.objects
assert bpy.data.objects["Ink Light"].data.type == "AREA"

# Running the script again does not duplicate objects.
count = len(bpy.data.objects)
api["main"]()
assert len(bpy.data.objects) == count

print("Ink_Splatter_GN: OK")
