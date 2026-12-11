import bpy
import math


# Animated ink splatter - Blender 5.3+
#
# Run this script from Blender's text editor.
# Each blot is a plain plane instanced by Geometry Nodes; its shape is
# computed entirely in the shader (4D noise, spikes, droplets).
# Nearby blots merge through capillarity: each plane knows its NEIGHBOURS
# closest blots and the shader joins them with a smooth minimum.
# No simulation, no cache. Eevee and Cycles give the same render.
# All settings live in the "Ink Splatter" modifier of the "Ink Splatter"
# object. The scene is lit only by "Ink Light", an area light placed above
# the paper, like the camera.

SPLAT_COUNT = 12
SEED = 0
AREA_WIDTH = 8.0
AREA_HEIGHT = 4.5
SIZE_MIN = 0.8
SIZE_MAX = 2.2
START_FRAME = 1.0
INTERVAL = 8.0
IRREGULARITY = 0.6
SPREAD_DURATION = 14.0
EVOLUTION = 0.6
DEFORMATION = 0.6
SPIKES = 0.6
DROPLETS = 0.35
CAPILLARITY = 0.35
INK_COLOR = (0.01, 0.01, 0.015, 1.0)

# Maximum radius of the main blot in plane space (-1..1).
# The rest of the plane leaves room for spikes, bridges and droplets.
MAX_RADIUS = 0.45
# Number of neighbouring blots each blot can merge with.
NEIGHBOURS = 3
# "Infinite" distance for missing neighbours.
FAR = 1.0e9
# Anti-aliasing width of the outline, in world units.
EDGE_SOFTNESS = 0.006

COLLECTION_NAME = "Ink_Splatter_GN"
GROUP_NAME = "Ink Splatter"
MODIFIER_NAME = "Ink Splatter"
GENERATED_TAG = "ink_splatter_gn_generated"
CYCLES_SAMPLES = 128

# Lighting: only "Ink Light" lights the scene, on a black background.
# Height of the light above the paper, below the camera (z = 10).
LIGHT_HEIGHT = 4.0
# Light size relative to the camera's field of view: larger than the frame
# so the lighting stays even right into the corners.
LIGHT_MARGIN = 2.0
# Target irradiance on the paper (W/m2). 2.7 gives an almost white paper
# without clipping.
PAPER_IRRADIANCE = 2.7

# Former (French) names of the generated objects, recognised so they are not
# duplicated when the script is run again in an existing .blend.
LEGACY_NAMES = {
    "Ink Splatter": "Taches d'encre",
    "Paper": "Papier",
    "Ink Camera": "Camera encre",
    "Ink Light": "Lumiere encre",
}


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

class NodeBuilder:
    def __init__(self, tree):
        self.nodes = tree.nodes
        self.links = tree.links

    def node(self, node_type, label, location):
        result = self.nodes.new(node_type)
        result.label = label
        result.location = location
        return result

    def connect(self, value, target):
        if isinstance(value, bpy.types.NodeSocket):
            self.links.new(value, target)
        else:
            target.default_value = value

    def math(self, operation, first, second=None, third=None, location=(0, 0),
             clamp=False):
        result = self.node("ShaderNodeMath", operation.lower(), location)
        result.operation = operation
        result.use_clamp = clamp
        self.connect(first, result.inputs[0])
        if second is not None:
            self.connect(second, result.inputs[1])
        if third is not None:
            self.connect(third, result.inputs[2])
        return result.outputs[0]

    def vector_math(self, operation, first, second=None, location=(0, 0)):
        result = self.node("ShaderNodeVectorMath", operation.lower(), location)
        result.operation = operation
        self.connect(first, result.inputs[0])
        if second is not None:
            name = "Scale" if operation == "SCALE" else 1
            self.connect(second, result.inputs[name])
        output = "Value" if operation in {"LENGTH", "DOT_PRODUCT", "DISTANCE"} else "Vector"
        return result.outputs[output]

    def combine(self, x, y, z, location):
        result = self.node("ShaderNodeCombineXYZ", "combine", location)
        for name, value in zip("XYZ", (x, y, z)):
            self.connect(value, result.inputs[name])
        return result.outputs["Vector"]

    def separate(self, vector, location):
        result = self.node("ShaderNodeSeparateXYZ", "separate", location)
        self.connect(vector, result.inputs["Vector"])
        return result.outputs["X"], result.outputs["Y"], result.outputs["Z"]

    def map_range(self, value, from_min, from_max, to_min, to_max, location,
                  interpolation="SMOOTHSTEP"):
        result = self.node("ShaderNodeMapRange", "map range", location)
        result.interpolation_type = interpolation
        result.clamp = True
        self.connect(value, result.inputs["Value"])
        self.connect(from_min, result.inputs["From Min"])
        self.connect(from_max, result.inputs["From Max"])
        self.connect(to_min, result.inputs["To Min"])
        self.connect(to_max, result.inputs["To Max"])
        return result.outputs["Result"]

    def noise_4d(self, label, vector, w, scale, detail, roughness, location):
        result = self.node("ShaderNodeTexNoise", label, location)
        result.noise_dimensions = "4D"
        self.connect(vector, result.inputs["Vector"])
        self.connect(w, result.inputs["W"])
        result.inputs["Scale"].default_value = scale
        result.inputs["Detail"].default_value = detail
        result.inputs["Roughness"].default_value = roughness
        return result


def enabled_socket(sockets, name):
    return next(item for item in sockets if item.name == name and item.enabled)


def make_collection():
    existing = next(
        (collection for collection in bpy.data.collections
         if collection.get(GENERATED_TAG)),
        None,
    )
    if existing is not None:
        return existing
    collection = bpy.data.collections.new(COLLECTION_NAME)
    collection[GENERATED_TAG] = True
    bpy.context.scene.collection.children.link(collection)
    return collection


def tagged_object(name, data, collection):
    tags = {name, LEGACY_NAMES.get(name)}
    existing = next(
        (obj for obj in collection.objects if obj.get(GENERATED_TAG) in tags),
        None,
    )
    if existing is not None:
        existing[GENERATED_TAG] = name
        existing.name = name
        if existing.data is not data and existing.data.name != name:
            existing.data.name = name
        return existing
    obj = bpy.data.objects.new(name, data)
    obj[GENERATED_TAG] = name
    collection.objects.link(obj)
    return obj


# ---------------------------------------------------------------------------
# Material: the blot shapes are computed here
# ---------------------------------------------------------------------------
#
# Each blot k is described by three instance attributes:
#   ink_k_a = (centre x, centre y, angle)
#   ink_k_b = (plane half-size, relative radius, seed)
#   ink_k_w = position in the 4D noise (changes while spreading)
# k = 0 for the blot itself, 1..NEIGHBOURS for its neighbours.
# Everything is computed from the world position: each plane draws exactly
# the same ink where it overlaps its neighbours.

def make_ink_material():
    material = bpy.data.materials.new("Ink")
    material[GENERATED_TAG] = True
    material.diffuse_color = INK_COLOR
    material.surface_render_method = "DITHERED"
    material.use_transparent_shadow = True
    tree = material.node_tree
    tree.nodes.clear()
    b = NodeBuilder(tree)

    def instance_attribute(name, location):
        result = b.node("ShaderNodeAttribute", name, location)
        result.attribute_type = "INSTANCER"
        result.attribute_name = name
        return result

    deformation = instance_attribute("ink_warp", (-3000, 800)).outputs["Fac"]
    spikes = instance_attribute("ink_spikes", (-3000, 600)).outputs["Fac"]
    droplets = instance_attribute("ink_drops", (-3000, 400)).outputs["Fac"]
    capillarity = instance_attribute("ink_capillarity", (-3000, 200)).outputs["Fac"]
    color = instance_attribute("ink_color", (-3000, 0)).outputs["Color"]
    spike_gain = b.math("MULTIPLY", spikes, 1.6, location=(-2800, 600))

    geometry = b.node("ShaderNodeNewGeometry", "World position", (-3000, 1100))
    world = b.vector_math("MULTIPLY", geometry.outputs["Position"], (1.0, 1.0, 0.0),
                          (-2800, 1100))

    def splat(k, y):
        """Signed distance (world units) to the outline of blot k."""
        x = -2600
        a = instance_attribute(f"ink_{k}_a", (x, y)).outputs["Vector"]
        params = instance_attribute(f"ink_{k}_b", (x, y - 200)).outputs["Vector"]
        w = instance_attribute(f"ink_{k}_w", (x, y - 400)).outputs["Fac"]
        cx, cy, angle = b.separate(a, (x + 200, y))
        half, radius, seed = b.separate(params, (x + 200, y - 200))

        centre = b.combine(cx, cy, 0.0, (x + 400, y))
        local = b.vector_math("SUBTRACT", world, centre, (x + 600, y))
        rotate = b.node("ShaderNodeVectorRotate", "Blot space", (x + 800, y))
        rotate.rotation_type = "Z_AXIS"
        rotate.invert = True
        b.connect(local, rotate.inputs["Vector"])
        b.connect(angle, rotate.inputs["Angle"])
        p = b.vector_math("SCALE", rotate.outputs["Vector"], b.math(
            "DIVIDE", 1.0, half, location=(x + 800, y - 250)), (x + 1000, y))

        # Each blot reads a different region of the noise.
        offset = b.vector_math("SCALE", (17.31, 41.17, 7.73), b.math(
            "MULTIPLY", seed, 10.0, location=(x + 400, y - 400)), (x + 600, y - 400))
        noise_position = b.vector_math("ADD", p, offset, (x + 1200, y - 100))

        # Organic distortion of the outline.
        warp_noise = b.noise_4d("Deformation", noise_position, w, 2.4, 6.0, 0.55,
                                (x + 1400, y))
        warp = b.vector_math("SUBTRACT", warp_noise.outputs["Color"],
                             (0.5, 0.5, 0.5), (x + 1600, y))
        warp = b.vector_math("MULTIPLY", warp, (1.0, 1.0, 0.0), (x + 1800, y))
        warp = b.vector_math("SCALE", warp, deformation, (x + 2000, y))
        warped = b.vector_math("ADD", p, warp, (x + 2200, y))
        distance = b.vector_math("LENGTH", warped, location=(x + 2400, y))

        # Radial spikes: noise read along the direction from the centre.
        direction = b.vector_math("NORMALIZE", p, location=(x + 1200, y - 400))
        direction = b.vector_math("ADD", direction, offset, (x + 1400, y - 400))
        spike_noise = b.noise_4d("Spikes", direction, seed, 14.0, 2.0, 0.5,
                                 (x + 1600, y - 400))
        spike = b.math("SUBTRACT", spike_noise.outputs["Fac"], 0.45,
                       location=(x + 1800, y - 400), clamp=True)
        spike = b.math("MULTIPLY", spike, 2.0, location=(x + 2000, y - 400))
        spike = b.math("POWER", spike, 2.5, location=(x + 2200, y - 400))
        spike = b.math("MULTIPLY", spike, spike_gain, location=(x + 2400, y - 400))
        outline = b.math("MULTIPLY_ADD", radius, spike, radius,
                         location=(x + 2600, y - 300))

        signed = b.math("SUBTRACT", distance, outline, location=(x + 2800, y))
        signed = b.math("MULTIPLY", signed, half, location=(x + 3000, y))
        # Blot not landed yet or missing neighbour: very far away.
        hidden = b.math("LESS_THAN", radius, 0.0001, location=(x + 2800, y - 200))
        signed = b.math("MULTIPLY_ADD", hidden, 1.0e4, signed, location=(x + 3200, y))
        return signed, p, radius, seed, noise_position

    own, own_p, own_radius, own_seed, own_noise_position = splat(0, 1100)
    merged = own
    for k in range(1, NEIGHBOURS + 1):
        other = splat(k, 1100 - k * 900)[0]
        merged = b.math("SMOOTH_MIN", merged, other, capillarity,
                        location=(1000, 1100 - k * 300))

    # Ragged edges, read in world space so they are continuous across blots.
    edge_noise = b.node("ShaderNodeTexNoise", "Ragged edge", (1000, 0))
    edge_noise.noise_dimensions = "3D"
    b.connect(world, edge_noise.inputs["Vector"])
    edge_noise.inputs["Scale"].default_value = 14.0
    edge_noise.inputs["Detail"].default_value = 3.0
    edge_noise.inputs["Roughness"].default_value = 0.6
    edge = b.math("MULTIPLY_ADD", edge_noise.outputs["Fac"], 0.07, -0.035,
                  location=(1200, 0))
    signed = b.math("ADD", merged, edge, location=(1400, 300))
    blob = b.map_range(signed, -EDGE_SOFTNESS, EDGE_SOFTNESS, 1.0, 0.0, (1600, 300))

    # Droplets thrown around the blot (drawn by the blot itself only).
    distance_to_centre = b.vector_math("LENGTH", own_p, location=(1000, -400))
    drop_cells = b.node("ShaderNodeTexVoronoi", "Droplets", (1000, -700))
    drop_cells.voronoi_dimensions = "4D"
    drop_cells.feature = "F1"
    b.connect(own_noise_position, drop_cells.inputs["Vector"])
    b.connect(own_seed, drop_cells.inputs["W"])
    drop_cells.inputs["Scale"].default_value = 9.0
    cell = b.node("ShaderNodeSeparateColor", "Random per cell", (1200, -800))
    b.connect(drop_cells.outputs["Color"], cell.inputs["Color"])
    drop_size = b.math("MULTIPLY_ADD", cell.outputs["Green"], 0.22, 0.06,
                       location=(1400, -850))
    drop_size = b.math("MULTIPLY", drop_size, b.math(
        "DIVIDE", own_radius, MAX_RADIUS, location=(1400, -1050)), location=(1600, -900))
    drop = b.math("SUBTRACT", drop_cells.outputs["Distance"], drop_size,
                  location=(1800, -700))
    drop = b.map_range(drop, -0.05, 0.05, 1.0, 0.0, (2000, -700))
    active_cell = b.math("LESS_THAN", cell.outputs["Red"], droplets,
                         location=(1600, -1150))
    near_blob = b.math("LESS_THAN", distance_to_centre, b.math(
        "MULTIPLY", own_radius, 2.0, location=(1400, -1300)), location=(1600, -1300))
    outside_blob = b.math("GREATER_THAN", distance_to_centre, b.math(
        "MULTIPLY", own_radius, 1.05, location=(1400, -1450)), location=(1600, -1450))
    drop = b.math("MULTIPLY", drop, active_cell, location=(2200, -700))
    drop = b.math("MULTIPLY", drop, near_blob, location=(2400, -700))
    drop = b.math("MULTIPLY", drop, outside_blob, location=(2600, -700))

    # Final mask, faded out before the plane's edge.
    alpha = b.math("MAXIMUM", blob, drop, location=(2800, 0))
    inside_plane = b.map_range(distance_to_centre, 0.9, 0.98, 1.0, 0.0, (2800, -250))
    alpha = b.math("MULTIPLY", alpha, inside_plane, location=(3000, 0))

    # Darker rim, like ink drying along its outline.
    rim = b.map_range(signed, -0.08, 0.0, 0.0, 1.0, (2800, 450))
    darker = b.node("ShaderNodeMix", "Darker rim", (3000, 450))
    darker.data_type = "RGBA"
    darker.blend_type = "MULTIPLY"
    b.connect(rim, darker.inputs["Factor"])
    b.connect(color, enabled_socket(darker.inputs, "A"))
    enabled_socket(darker.inputs, "B").default_value = (0.35, 0.35, 0.35, 1.0)

    shader = b.node("ShaderNodeBsdfPrincipled", "Wet ink", (3300, 300))
    b.connect(enabled_socket(darker.outputs, "Result"), shader.inputs["Base Color"])
    shader.inputs["Roughness"].default_value = 0.3
    shader.inputs["Specular IOR Level"].default_value = 0.15
    b.connect(alpha, shader.inputs["Alpha"])
    output = b.node("ShaderNodeOutputMaterial", "Output", (3600, 300))
    output.target = "ALL"
    b.connect(shader.outputs["BSDF"], output.inputs["Surface"])
    return material


# ---------------------------------------------------------------------------
# Geometry Nodes: position, size, timing and neighbours of each blot
# ---------------------------------------------------------------------------

def make_node_group(material):
    group = bpy.data.node_groups.new(GROUP_NAME, "GeometryNodeTree")
    group[GENERATED_TAG] = True

    def socket(name, socket_type, default=None, minimum=None, maximum=None,
               description="", direction="INPUT"):
        item = group.interface.new_socket(
            name=name, in_out=direction, socket_type=socket_type)
        if default is not None:
            item.default_value = default
        if minimum is not None:
            item.min_value = minimum
        if maximum is not None:
            item.max_value = maximum
        item.description = description
        return item

    socket("Geometry", "NodeSocketGeometry", direction="OUTPUT")
    socket("Splat Count", "NodeSocketInt", SPLAT_COUNT, 1, 1000)
    socket("Seed", "NodeSocketInt", SEED, 0, 100000,
           "Changes the random positions, sizes and shapes.")
    socket("Area Width", "NodeSocketFloat", AREA_WIDTH, 0.0, 1000.0)
    socket("Area Height", "NodeSocketFloat", AREA_HEIGHT, 0.0, 1000.0)
    socket("Min Size", "NodeSocketFloat", SIZE_MIN, 0.01, 100.0,
           "Minimum diameter of the main blot.")
    socket("Max Size", "NodeSocketFloat", SIZE_MAX, 0.01, 100.0)
    socket("Start Frame", "NodeSocketFloat", START_FRAME, -10000.0, 10000.0)
    socket("Interval", "NodeSocketFloat", INTERVAL, 0.0, 1000.0,
           "Frames between two blots landing.")
    socket("Irregularity", "NodeSocketFloat", IRREGULARITY, 0.0, 1.0,
           "Random variation of the interval.")
    socket("Spread Duration", "NodeSocketFloat", SPREAD_DURATION, 1.0, 1000.0,
           "Frames for a blot to reach its final size.")
    socket("Evolution", "NodeSocketFloat", EVOLUTION, 0.0, 10.0,
           "Shape change while spreading. The shape freezes afterwards.")
    socket("Deformation", "NodeSocketFloat", DEFORMATION, 0.0, 1.5,
           "Irregularity of the outline.")
    socket("Spikes", "NodeSocketFloat", SPIKES, 0.0, 1.0,
           "Length of the radial spikes.")
    socket("Droplets", "NodeSocketFloat", DROPLETS, 0.0, 1.0,
           "Density of the droplets around the blot.")
    socket("Capillarity", "NodeSocketFloat", CAPILLARITY, 0.0, 2.0,
           "Distance (world units) at which two blots join "
           "through an ink bridge. 0: plain overlap.")
    socket("Color", "NodeSocketColor", INK_COLOR)
    socket("Material", "NodeSocketMaterial", material)

    b = NodeBuilder(group)
    inputs = b.node("NodeGroupInput", "Settings", (-2000, 0))
    output = b.node("NodeGroupOutput", "Blots", (5200, 0))
    i = inputs.outputs

    def random_value(data_type, minimum, maximum, seed_offset, location):
        result = b.node("FunctionNodeRandomValue", "random", location)
        result.data_type = data_type
        b.connect(minimum, enabled_socket(result.inputs, "Min"))
        b.connect(maximum, enabled_socket(result.inputs, "Max"))
        seed = b.node("FunctionNodeIntegerMath", "seed",
                      (location[0] - 200, location[1] - 150))
        seed.operation = "ADD"
        b.connect(i["Seed"], seed.inputs[0])
        seed.inputs[1].default_value = seed_offset
        b.connect(seed.outputs[0], result.inputs["Seed"])
        return enabled_socket(result.outputs, "Value")

    def named(name, data_type, location):
        result = b.node("GeometryNodeInputNamedAttribute", name, location)
        result.data_type = data_type
        result.inputs["Name"].default_value = name
        return result.outputs["Attribute"]

    def store(geometry, name, data_type, value, location):
        result = b.node("GeometryNodeStoreNamedAttribute", name, location)
        result.data_type = data_type
        result.domain = "POINT"
        result.inputs["Name"].default_value = name
        b.connect(geometry, result.inputs["Geometry"])
        b.connect(value, result.inputs["Value"])
        return result.outputs["Geometry"]

    def switch(data_type, condition, if_false, if_true, location):
        result = b.node("GeometryNodeSwitch", "switch", location)
        result.input_type = data_type
        b.connect(condition, result.inputs["Switch"])
        b.connect(if_false, result.inputs["False"])
        b.connect(if_true, result.inputs["True"])
        return result.outputs["Output"]

    def sample(geometry, data_type, value, index, location):
        result = b.node("GeometryNodeSampleIndex", "neighbour", location)
        result.data_type = data_type
        result.domain = "POINT"
        b.connect(geometry, result.inputs["Geometry"])
        b.connect(value, result.inputs["Value"])
        b.connect(index, result.inputs["Index"])
        return result.outputs["Value"]

    # --- Points: random position, stacking order by index ------------------
    index = b.node("GeometryNodeInputIndex", "Index", (-1700, 800)).outputs["Index"]
    area = b.combine(i["Area Width"], i["Area Height"], 1.0, (-1500, 1100))
    position = random_value("FLOAT_VECTOR", (-0.5, -0.5, 0.0), (0.5, 0.5, 0.0),
                            1, (-1500, 900))
    position = b.vector_math("MULTIPLY", position, area, (-1300, 1000))
    layer = b.combine(0.0, 0.0, b.math("MULTIPLY", index, 0.002, location=(-1500, 650)),
                      (-1300, 800))
    position = b.vector_math("ADD", position, layer, (-1100, 900))

    points = b.node("GeometryNodePoints", "One position per blot", (-900, 900))
    b.connect(i["Splat Count"], points.inputs["Count"])
    b.connect(position, points.inputs["Position"])
    # The "id" attribute keeps random values stable when points are deleted.
    geometry = store(points.outputs["Points"], "id", "INT", index, (-700, 900))

    # --- Timing: start = start frame + id * interval +/- irregularity -----
    stable_id = b.node("GeometryNodeInputID", "ID", (-1700, 300)).outputs["ID"]
    jitter = random_value("FLOAT", -0.5, 0.5, 2, (-1500, 150))
    jitter = b.math("MULTIPLY", jitter, i["Irregularity"], location=(-1300, 150))
    slot = b.math("ADD", stable_id, jitter, location=(-1150, 250))
    start = b.math("MULTIPLY_ADD", slot, i["Interval"], i["Start Frame"],
                   location=(-1000, 300))
    frame = b.node("GeometryNodeInputSceneTime", "Time", (-1700, 500)).outputs["Frame"]
    age = b.math("SUBTRACT", frame, start, location=(-850, 400))
    progress = b.math("DIVIDE", age, i["Spread Duration"], location=(-700, 400),
                      clamp=True)
    # Cubic ease-out: fast impact, then slowing down.
    eased = b.math("SUBTRACT", 1.0, progress, location=(-550, 400))
    eased = b.math("POWER", eased, 3.0, location=(-400, 400))
    eased = b.math("SUBTRACT", 1.0, eased, location=(-250, 400))

    size = random_value("FLOAT", i["Min Size"], i["Max Size"], 3, (-850, 0))
    half = b.math("DIVIDE", size, 2.0 * MAX_RADIUS, location=(-650, 0))
    angle = random_value("FLOAT", 0.0, 2.0 * math.pi, 4, (-850, -250))
    shape_seed = random_value("FLOAT", 0.0, 1.0, 5, (-850, -500))
    evolution = b.math("MULTIPLY_ADD", eased, i["Evolution"], b.math(
        "MULTIPLY", shape_seed, 10.0, location=(-650, -500)), location=(-450, -400))

    for number, (name, value) in enumerate([
        ("ink_age", age),
        ("ink_half", half),
        ("ink_angle", angle),
        ("ink_seed", shape_seed),
        ("ink_w", evolution),
        ("ink_radius", b.math("MULTIPLY", eased, MAX_RADIUS, location=(-100, 500))),
        # Final radius in world units: used to pick the neighbours, which
        # therefore stay the same for the whole animation.
        ("ink_reach", b.math("MULTIPLY", size, 0.5, location=(-650, -150))),
    ]):
        geometry = store(geometry, name, "FLOAT", value, (-500 + number * 200, 900))

    # --- Neighbours: the NEIGHBOURS blots whose outline is closest -------
    own_index = b.math("ADD", index, 0.0, location=(900, 1300))
    geometry = store(geometry, "ink_nb", "FLOAT_VECTOR",
                     b.combine(own_index, own_index, own_index, (1100, 1300)), (900, 900))
    geometry = store(geometry, "ink_nd", "FLOAT_VECTOR", (FAR, FAR, FAR), (1100, 900))

    repeat_in = b.node("GeometryNodeRepeatInput", "For each blot", (1300, 900))
    repeat_out = b.node("GeometryNodeRepeatOutput", "Neighbours found", (3300, 900))
    repeat_in.pair_with_output(repeat_out)
    b.connect(i["Splat Count"], repeat_in.inputs["Iterations"])
    b.connect(geometry, repeat_in.inputs["Geometry"])
    loop_geometry = repeat_in.outputs["Geometry"]
    other = repeat_in.outputs["Iteration"]

    here = b.node("GeometryNodeInputPosition", "Position", (1300, 600)).outputs["Position"]
    reach = named("ink_reach", "FLOAT", (1300, 450))
    there = sample(loop_geometry, "FLOAT_VECTOR", here, other, (1500, 700))
    there_reach = sample(loop_geometry, "FLOAT", reach, other, (1500, 450))
    flat = b.vector_math("MULTIPLY", b.vector_math("SUBTRACT", here, there, (1700, 700)),
                         (1.0, 1.0, 0.0), (1850, 700))
    gap = b.math("SUBTRACT", b.vector_math("LENGTH", flat, location=(2000, 700)),
                 b.math("ADD", reach, there_reach, location=(1700, 450)),
                 location=(2150, 650))
    itself = b.node("FunctionNodeCompare", "Itself", (1700, 250))
    itself.data_type = "INT"
    itself.operation = "EQUAL"
    b.connect(index, itself.inputs["A"])
    b.connect(other, itself.inputs["B"])
    gap = switch("FLOAT", itself.outputs["Result"], gap, FAR, (2300, 650))

    n1, n2, n3 = b.separate(named("ink_nb", "FLOAT_VECTOR", (1700, 0)), (1900, 0))
    d1, d2, d3 = b.separate(named("ink_nd", "FLOAT_VECTOR", (1700, -300)), (1900, -300))
    other_float = b.math("ADD", other, 0.0, location=(1900, 250))
    closer1 = b.math("LESS_THAN", gap, d1, location=(2450, 400))
    closer2 = b.math("LESS_THAN", gap, d2, location=(2450, 250))
    closer3 = b.math("LESS_THAN", gap, d3, location=(2450, 100))
    # Insertion into the sorted list of the three closest.
    new_n1 = switch("FLOAT", closer1, n1, other_float, (2650, 0))
    new_n2 = switch("FLOAT", closer1, switch(
        "FLOAT", closer2, n2, other_float, (2450, -100)), n1, (2650, -150))
    new_n3 = switch("FLOAT", closer2, switch(
        "FLOAT", closer3, n3, other_float, (2450, -250)), n2, (2650, -300))
    new_d1 = switch("FLOAT", closer1, d1, gap, (2650, -450))
    new_d2 = switch("FLOAT", closer1, switch(
        "FLOAT", closer2, d2, gap, (2450, -550)), d1, (2650, -600))
    new_d3 = switch("FLOAT", closer2, switch(
        "FLOAT", closer3, d3, gap, (2450, -700)), d2, (2650, -750))

    # Both lists are evaluated on the same geometry before being written.
    capture = b.node("GeometryNodeCaptureAttribute", "New list", (2900, 900))
    capture.domain = "POINT"
    capture.capture_items.new("VECTOR", "Neighbours")
    capture.capture_items.new("VECTOR", "Distances")
    b.connect(loop_geometry, capture.inputs["Geometry"])
    b.connect(b.combine(new_n1, new_n2, new_n3, (2850, 0)), capture.inputs["Neighbours"])
    b.connect(b.combine(new_d1, new_d2, new_d3, (2850, -450)), capture.inputs["Distances"])
    loop_geometry = store(capture.outputs["Geometry"], "ink_nb", "FLOAT_VECTOR",
                          capture.outputs["Neighbours"], (3050, 1000))
    loop_geometry = store(loop_geometry, "ink_nd", "FLOAT_VECTOR",
                          capture.outputs["Distances"], (3050, 800))
    b.connect(loop_geometry, repeat_out.inputs["Geometry"])
    geometry = repeat_out.outputs["Geometry"]

    # --- Parameters of the blot (k = 0) and its neighbours (k = 1..3) ----
    half = named("ink_half", "FLOAT", (3300, 400))
    angle = named("ink_angle", "FLOAT", (3300, 250))
    radius = named("ink_radius", "FLOAT", (3300, 100))
    seed = named("ink_seed", "FLOAT", (3300, -50))
    w = named("ink_w", "FLOAT", (3300, -200))
    neighbours = b.separate(named("ink_nb", "FLOAT_VECTOR", (3300, -400)), (3500, -400))
    distances = b.separate(named("ink_nd", "FLOAT_VECTOR", (3300, -600)), (3500, -600))

    packed = []
    for k in range(NEIGHBOURS + 1):
        y = -900 - k * 500
        if k == 0:
            values = (here, angle, half, radius, seed, w)
        else:
            values = tuple(
                sample(geometry, data_type, value, neighbours[k - 1],
                       (3700, y - column * 80))
                for column, (data_type, value) in enumerate([
                    ("FLOAT_VECTOR", here), ("FLOAT", angle), ("FLOAT", half),
                    ("FLOAT", radius), ("FLOAT", seed), ("FLOAT", w)]))
        centre, angle_k, half_k, radius_k, seed_k, w_k = values
        cx, cy, _ = b.separate(centre, (3900, y))
        if k > 0:
            # Missing neighbour: zero radius, so the shader ignores it.
            missing = b.math("GREATER_THAN", distances[k - 1], FAR * 0.5,
                             location=(3900, y - 200))
            radius_k = switch("FLOAT", missing, radius_k, 0.0, (4100, y - 200))
        packed += [
            (f"ink_{k}_a", "FLOAT_VECTOR", b.combine(cx, cy, angle_k, (4300, y))),
            (f"ink_{k}_b", "FLOAT_VECTOR",
             b.combine(half_k, radius_k, seed_k, (4300, y - 150))),
            (f"ink_{k}_w", "FLOAT", w_k),
        ]
    packed += [
        ("ink_warp", "FLOAT", i["Deformation"]),
        ("ink_spikes", "FLOAT", i["Spikes"]),
        ("ink_drops", "FLOAT", i["Droplets"]),
        ("ink_capillarity", "FLOAT", i["Capillarity"]),
        ("ink_color", "FLOAT_COLOR", i["Color"]),
    ]
    for number, (name, data_type, value) in enumerate(packed):
        geometry = store(geometry, name, data_type, value, (3500 + number * 30, 1400 - number * 40))

    # Blots that have not landed yet are removed after finding the neighbours.
    delete = b.node("GeometryNodeDeleteGeometry", "Blots not landed yet", (4400, 900))
    delete.domain = "POINT"
    b.connect(geometry, delete.inputs["Geometry"])
    b.connect(b.math("LESS_THAN", named("ink_age", "FLOAT", (4200, 700)), 0.0,
                     location=(4400, 700)), delete.inputs["Selection"])

    # The plane carries the blot: its size leaves room for the spatter.
    grid = b.node("GeometryNodeMeshGrid", "Carrier plane", (4400, 400))
    grid.inputs["Size X"].default_value = 1.0
    grid.inputs["Size Y"].default_value = 1.0
    grid.inputs["Vertices X"].default_value = 2
    grid.inputs["Vertices Y"].default_value = 2
    set_material = b.node("GeometryNodeSetMaterial", "Ink", (4600, 400))
    b.connect(grid.outputs["Mesh"], set_material.inputs["Geometry"])
    b.connect(i["Material"], set_material.inputs["Material"])

    rotation = b.node("FunctionNodeEulerToRotation", "Rotation", (4600, 200))
    b.connect(b.combine(0.0, 0.0, named("ink_angle", "FLOAT", (4200, 200)), (4400, 200)),
              rotation.inputs["Euler"])
    instances = b.node("GeometryNodeInstanceOnPoints", "One plane per blot", (4900, 600))
    b.connect(delete.outputs["Geometry"], instances.inputs["Points"])
    b.connect(set_material.outputs["Geometry"], instances.inputs["Instance"])
    b.connect(rotation.outputs["Rotation"], instances.inputs["Rotation"])
    b.connect(b.math("MULTIPLY", named("ink_half", "FLOAT", (4400, 0)), 2.0,
                     location=(4600, 0)), instances.inputs["Scale"])
    b.connect(instances.outputs["Instances"], output.inputs["Geometry"])
    return group


# ---------------------------------------------------------------------------
# Scene: paper, orthographic camera, Eevee and Cycles set up identically
# ---------------------------------------------------------------------------

def setup_scene(collection):
    scene = bpy.context.scene
    engines = {item.identifier for item in
               bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items}
    scene.render.engine = next(
        engine for engine in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT") if engine in engines)
    scene.render.resolution_x = 1920
    scene.render.resolution_y = 1080
    scene.frame_start = 1
    scene.frame_end = int(START_FRAME + SPLAT_COUNT * INTERVAL + SPREAD_DURATION + 24)
    scene.view_settings.view_transform = "Standard"

    # Cycles: enough transparent bounces for the stacked planes.
    scene.cycles.samples = CYCLES_SAMPLES
    scene.cycles.use_denoising = True
    scene.cycles.transparent_max_bounces = 128

    paper_mesh = bpy.data.meshes.new("Paper")
    half_w, half_h = AREA_WIDTH, AREA_HEIGHT
    paper_mesh.from_pydata(
        [(-half_w, -half_h, -0.01), (half_w, -half_h, -0.01),
         (half_w, half_h, -0.01), (-half_w, half_h, -0.01)],
        [], [(0, 1, 2, 3)])
    paper = tagged_object("Paper", paper_mesh, collection)
    if paper.data is not paper_mesh:
        bpy.data.meshes.remove(paper_mesh)
    paper_material = bpy.data.materials.new("Paper")
    paper_material.diffuse_color = (0.92, 0.9, 0.85, 1.0)
    shader = paper_material.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (0.92, 0.9, 0.85, 1.0)
    shader.inputs["Roughness"].default_value = 0.9
    paper.data.materials.clear()
    paper.data.materials.append(paper_material)

    camera_data = bpy.data.cameras.new("Ink Camera")
    camera = tagged_object("Ink Camera", camera_data, collection)
    if camera.data is not camera_data:
        bpy.data.cameras.remove(camera_data)
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = max(AREA_WIDTH, AREA_HEIGHT * 16 / 9) + SIZE_MAX
    camera.location = (0.0, 0.0, 10.0)
    camera.rotation_euler = (0.0, 0.0, 0.0)
    scene.camera = camera

    setup_light(scene, camera, collection)

    # Black background: the world lights nothing, only "Ink Light" counts.
    world = scene.world or bpy.data.worlds.new("World")
    scene.world = world
    background = world.node_tree.nodes.get("Background")
    if background is not None:
        background.inputs["Color"].default_value = (0.0, 0.0, 0.0, 1.0)
        background.inputs["Strength"].default_value = 0.0

    # No other light may light the scene.
    for obj in scene.objects:
        if obj.type == "LIGHT" and obj.get(GENERATED_TAG) != "Ink Light":
            obj.hide_render = True
            obj.hide_viewport = True


def rectangle_form_factor(width, height, distance):
    """Fraction of a parallel rectangle's light received below its centre."""
    x = width / 2.0 / distance
    y = height / 2.0 / distance
    # Classic formula for a rectangle with one corner right above the lit
    # point; the centre sees four such rectangles.
    root_x = math.sqrt(1.0 + x * x)
    root_y = math.sqrt(1.0 + y * y)
    total = (x / root_x * math.atan(y / root_x) + y / root_y * math.atan(x / root_y))
    return 4.0 * total / (2.0 * math.pi)


def setup_light(scene, camera, collection):
    """Area light above the paper, facing down."""
    light_data = bpy.data.lights.new("Ink Light", "AREA")
    light = tagged_object("Ink Light", light_data, collection)
    if light.data is not light_data:
        old = light.data
        light.data = light_data
        if old.users == 0:
            bpy.data.lights.remove(old)
        light_data.name = "Ink Light"

    view_width = camera.data.ortho_scale
    view_height = view_width * scene.render.resolution_y / scene.render.resolution_x
    width = view_width * LIGHT_MARGIN
    height = view_height * LIGHT_MARGIN
    light_data.shape = "RECTANGLE"
    light_data.size = width
    light_data.size_y = height
    light_data.color = (1.0, 1.0, 1.0)
    # Emitted power giving PAPER_IRRADIANCE below the centre.
    light_data.energy = (PAPER_IRRADIANCE * width * height
                         / rectangle_form_factor(width, height, LIGHT_HEIGHT))
    light.location = (0.0, 0.0, LIGHT_HEIGHT)
    light.rotation_euler = (0.0, 0.0, 0.0)
    # The camera sees through the light, which sits between it and the paper.
    light.visible_camera = False


def main():
    if bpy.app.version < (5, 3, 0):
        raise RuntimeError("This script requires Blender 5.3 or newer.")

    collection = make_collection()
    mesh = bpy.data.meshes.new("Ink Splatter")
    host = tagged_object("Ink Splatter", mesh, collection)
    if host.data is not mesh:
        bpy.data.meshes.remove(mesh)

    material = make_ink_material()
    group = make_node_group(material)
    modifier = next((item for item in host.modifiers if item.type == "NODES"), None)
    if modifier is None:
        modifier = host.modifiers.new(MODIFIER_NAME, "NODES")
    modifier.name = MODIFIER_NAME
    modifier.node_group = group
    # The ink is absorbed by the paper: only the camera sees it. It casts no
    # shadow or occlusion, on the paper or on other blots. Otherwise, in
    # Cycles, dark arcs show up at the edges of the stacked planes.
    host.visible_shadow = False
    host.visible_diffuse = False
    host.visible_glossy = False
    host.visible_transmission = False
    host.visible_volume_scatter = False

    setup_scene(collection)

    if bpy.context.view_layer.objects.get(host.name) is not None:
        for obj in bpy.context.view_layer.objects:
            obj.select_set(False)
        bpy.context.view_layer.objects.active = host
        host.select_set(True)
    return host


if __name__ == "__main__":
    main()
