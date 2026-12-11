"""Run with Blender 5.3: blender --background --factory-startup --python-exit-code 1 --python this_file."""

import math
import os
import runpy

import bpy


script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "X_Relations_GN_3D.py")
api = runpy.run_path(script)
api["main"]()
scene = bpy.context.scene
obj = scene.objects["Cube"]
modifier = obj.modifiers[-1]
group = modifier.node_group
inputs = {item.name: item.identifier for item in group.interface.items_tree
          if item.item_type == "SOCKET" and item.in_out == "INPUT"}


def setting(name, value):
    getattr(modifier.properties.inputs, inputs[name]).value = value


def mesh(frame=1):
    scene.frame_set(frame)
    obj.update_tag()
    bpy.context.view_layer.update()
    evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    result = evaluated.to_mesh()
    vertices = [v.co.copy() for v in result.vertices]
    edges = [tuple(e.vertices) for e in result.edges]
    evaluated.to_mesh_clear()
    return vertices, edges


setting("Nombre de points", 10)
setting("Tolerance longitude", 0.7)
output = next(n for n in group.nodes if n.bl_idname == "NodeGroupOutput")
points_node = next(n for n in group.nodes if n.label == "Nombre reel de points")
point_socket = points_node.inputs["Geometry"].links[0].from_socket
segment_socket = next(n for n in group.nodes if n.label == "Segments en courbes").inputs["Mesh"].links[0].from_socket
group.links.new(point_socket, output.inputs["Geometry"])
points, _ = mesh()
assert len(points) == 10
group.links.new(segment_socket, output.inputs["Geometry"])


def edges():
    vertices, result = mesh()
    pairs = []
    for a, b in result:
        indices = [min(range(len(points)), key=lambda i: (points[i] - vertices[k]).length_squared)
                   for k in (a, b)]
        assert all((points[i] - vertices[k]).length < 0.00001 for i, k in zip(indices, (a, b)))
        pairs.append(tuple(indices))
    return pairs


def prime(n):
    return n > 1 and all(n % d for d in range(2, math.isqrt(n) + 1))


for mode in range(13):
    setting("Relation", mode)
    actual = edges()
    if mode in (0, 1, 10):
        assert len(actual) == 30, (mode, len(actual))
        for i in range(10):
            neighbors = [b for a, b in actual if a == i]
            assert len(neighbors) == 3 and len(set(neighbors)) == 3 and i not in neighbors
            if mode != 10:
                expected = sorted((j for j in range(10) if j != i),
                                  key=lambda j: (points[i] - points[j]).length,
                                  reverse=mode == 1)[:3]
                assert set(neighbors) == set(expected), (mode, i, neighbors, expected)
    if mode == 2:
        expected = {(i, j) for i in range(10) for j in range(i + 1, 10)
                    if abs((points[i] - points[j]).length - 0.5) <= 0.05}
        assert set(actual) == expected
    if mode == 3:
        expected = {(i, j) for i in range(10) for j in range(i + 1, 10)
                    if abs(points[i].z - points[j].z) <= 0.1}
        assert set(actual) == expected
    if mode == 4:
        def longitude(p):
            return math.atan2(p.y, p.x)

        def angle_distance(a, b):
            delta = abs(longitude(a) - longitude(b))
            return min(delta, 2 * math.pi - delta)

        expected = {(i, j) for i in range(10) for j in range(i + 1, 10)
                    if angle_distance(points[i], points[j]) <= 0.7}
        assert expected
        assert set(actual) == expected
    if mode == 5:
        assert set(actual) == {(i, j) for i in range(10) for j in range(i + 1, min(10, i + 4))}
    if mode == 6:
        assert set(actual) == {(i, j) for i in range(10) for j in range(i + 1, 10)
                               if j - i in (1, 2, 3, 5, 8)}
    if mode == 7:
        assert set(actual) == {(i, j) for i in range(10) for j in range(i + 1, 10) if prime(i + j)}
    if mode == 8:
        assert set(actual) == {(i, j) for i in range(1, 10) for j in range(i + 1, 10) if j % i == 0}
    if mode == 9:
        assert set(actual) == {(i, 9 - i) for i in range(5)}
    if mode == 11:
        assert len(actual) == 9
        parent = list(range(10))

        def root(i):
            while parent[i] != i:
                i = parent[i]
            return i

        cost = sum((points[a] - points[b]).length for a, b in actual)
        for a, b in actual:
            x, y = root(a), root(b)
            assert x != y, actual
            parent[x] = y
        parent = list(range(10))
        expected = 0.0
        for length, a, b in sorted(((points[i] - points[j]).length, i, j)
                                   for i in range(10) for j in range(i + 1, 10)):
            x, y = root(a), root(b)
            if x != y:
                parent[x] = y
                expected += length
        assert abs(cost - expected) < 0.00001, (cost, expected)
    if mode == 12:
        assert len(actual) == 24, len(actual)

setting("Relation", 10)
setting("Repartition", 2)
group.links.new(point_socket, output.inputs["Geometry"])
points, _ = mesh()
group.links.new(segment_socket, output.inputs["Geometry"])
first_random = edges()
assert edges() == first_random
setting("Graine", 21)
assert edges() != first_random
setting("Graine", 20)
setting("Repartition", 0)
group.links.new(point_socket, output.inputs["Geometry"])
points, _ = mesh()
group.links.new(segment_socket, output.inputs["Geometry"])
setting("Relation", 5)
setting("Filtre des nombres", 2)
assert set(edges()) == {(2, 3), (2, 5), (3, 5), (5, 7)}
setting("Relations sur selection", True)
assert set(edges()) == {(2, 3), (2, 5), (2, 7), (3, 5), (3, 7), (5, 7)}
setting("Relation", 11)
assert len(edges()) == 3
setting("Relation", 12)
assert len(edges()) > 0
setting("Relations sur selection", False)
assert all(a in (2, 3, 5, 7) and b in (2, 3, 5, 7) for a, b in edges())
setting("Relations sur selection", True)
setting("Nombre de points", 2)
for mode in range(13):
    setting("Relation", mode)
    assert not edges(), mode

setting("Filtre des nombres", 0)
setting("Relations sur selection", False)
group.links.new(point_socket, output.inputs["Geometry"])
setting("Nombre de points", 10000)
vertices, _ = mesh()
assert len(vertices) == 200, len(vertices)
setting("Repartition", 7)
setting("Subdivisions icosphere", 6)
vertices, _ = mesh()
assert len(vertices) == 162, len(vertices)

setting("Repartition", 0)
setting("Nombre de points", 10)
setting("Relation", 5)
instances = next(n for n in group.nodes if n.label == "Points lumineux")
realize = group.nodes.new("GeometryNodeRealizeInstances")
group.links.new(instances.outputs["Instances"], realize.inputs["Geometry"])
group.links.new(realize.outputs["Geometry"], output.inputs["Geometry"])
at_one, _ = mesh(1)
at_25, _ = mesh(25)
at_49, _ = mesh(49)
assert len(at_one) == 24 * 42
assert any((a - b).length > 0.01 for a, b in zip(at_one, at_25))
assert all((a - b).length < 0.0001 for a, b in zip(at_one, at_49))

join = next(n for n in group.nodes if n.bl_idname == "GeometryNodeJoinGeometry" and n.label == "Resultat")
group.links.new(join.outputs["Geometry"], realize.inputs["Geometry"])
setting("Afficher les points lumineux", True)
visible, _ = mesh()
setting("Afficher les points lumineux", False)
hidden, _ = mesh()
assert len(visible) - len(hidden) == 24 * 42
setting("Afficher les liens", False)
assert not mesh()[0]

material = next(m for m in bpy.data.materials if m.get("x_modulo_luminous"))
material.node_tree.nodes.get("Emission").inputs["Strength"].default_value = 7.0
api["main"]()
assert sum(bool(m.node_group.get("x_relations_3d")) for m in obj.modifiers
           if m.type == "NODES" and m.node_group) == 1
assert material.node_tree.nodes.get("Emission").inputs["Strength"].default_value == 7.0

text = bpy.data.texts.new("Test script autonome")
with open(script, encoding="utf-8") as source:
    text.from_string(source.read())
assert not text.filepath
previous_group = obj.modifiers[-1].node_group.as_pointer()
area = bpy.context.screen.areas[0]
original_area_type = area.type
area.type = "TEXT_EDITOR"
area.spaces.active.text = text
with bpy.context.temp_override(area=area):
    assert bpy.ops.text.run_script() == {"FINISHED"}
assert obj.modifiers[-1].node_group.as_pointer() != previous_group
area.type = original_area_type
bpy.data.texts.remove(text)

print("All relation tests passed.")
