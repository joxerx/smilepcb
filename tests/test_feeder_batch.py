"""Synthetic lane crossings. No specific keyboard or fixture coordinates."""

import math
import time

import pytest
from smilepcb.keyboard_routing.feeder_batch import eligible_batch
from smilepcb.keyboard_routing.feeder_grid import Scene, heading, negotiate, spans


def test_local_cases_stay_on_the_existing_path():
    assert not eligible_batch({}, 100)
    assert not eligible_batch({"a": 2}, 100)
    assert not eligible_batch({"a": 1, "b": 1}, 30)
    assert eligible_batch({"a": 1, "b": 1}, 90)


@pytest.mark.parametrize(
    "a,b", [((3, 5), (11, 5)), ((2, 1), (2, 1)), ((4, 8), (9, 2)), ((9, 2), (4, 8)), ((4, 8), (0, 0))]
)
def test_scanline_matches_segment_distance(a, b):
    r = 2.37
    actual = {(x, y) for y, l, u in spans(a, b, r) for x in range(l, u + 1)}
    dx, dy = b[0] - a[0], b[1] - a[1]
    expected = set()
    for x in range(-4, 16):
        for y in range(-4, 16):
            t = ((x - a[0]) * dx + (y - a[1]) * dy) / (dx * dx + dy * dy or 1)
            t = min(1, max(0, t))
            if math.hypot(x - a[0] - t * dx, y - a[1] - t * dy) <= r:
                expected.add((x, y))
    assert actual == expected


def crossing():
    # Narrow corridors cross on one face. Only one can change layers.
    s = object.__new__(Scene)
    s.step, s.wire, s.via, s.gap = 112500, 75000, 250000, 173000
    s.x0 = s.y0 = 0
    s.w = s.h = 83
    s.size = s.w * s.h
    s.faces = (0, 2)
    s.ids = {"vertical": 1, "horizontal": 2}
    s.stamp_cache = {}
    s.free = bytearray([255]) * (s.size * 2)
    s.no_via = bytearray([255]) * s.size
    s.goals = bytearray(s.size * 2)
    for key in ("costs", "prev", "pressure", "history", "via_pressure", "via_history"):
        setattr(s, key, [0] * (s.size * 2))

    def at(x, y):
        return y * s.w + x

    for i in range(10, 73):
        s.free[at(i, 41)] = s.free[at(41, i)] = 0
        s.free[at(i, 41) + s.size] = 0
        if 6 < abs(i - 41) < 23:
            s.no_via[at(i, 41)] = 0
    s.start, s.anchors = {}, {}
    for net, a, b, c in [(1, at(41, 9), at(41, 10), at(41, 72)), (2, at(9, 41), at(10, 41), at(72, 41))]:
        s.start[net] = {b: [s.point(a), s.point(b)]}
        s.goals[c] = net
        s.anchors[net] = [s.point(c)]
    return s


def test_negotiation_uses_layer_bridge_and_converges():
    scene = crossing()
    result, passes = negotiate(scene, time.monotonic() + 2)
    assert passes > 1
    assert {net: len(vias) for net, legs, vias in result} == {"vertical": 0, "horizontal": 2}
    assert [face for face, points in result[1][1]] == [0, 2, 0]
    assert not any(scene.costs)
    assert negotiate(crossing(), time.monotonic() + 2) == (result, passes)


def test_missing_route_and_deadline_do_not_publish_partial_solution():
    scene = crossing()
    scene.start[2].clear()
    with pytest.raises(ValueError):
        negotiate(scene, time.monotonic() + 2)
    with pytest.raises(TimeoutError):
        negotiate(crossing(), time.monotonic() - 1)
    with pytest.raises(ValueError):
        heading((0, 0), (3, 1))


def test_embedded_python_reconstructs_both_via_legs():
    import os
    import subprocess
    from pathlib import Path

    interpreter = os.environ.get("SMILEPCB_KICAD_PYTHON")
    if not interpreter:
        pytest.skip("Select native KiCad interpreter")
    script = """from types import SimpleNamespace
from smilepcb.keyboard_routing.feeder_grid import plans
s = SimpleNamespace(faces=(0, 2), size=100,
                    start={1:{10:[(9,0),(10,0)]}}, point=lambda k:(k%100,0))
legs, vias = plans(s, 1, [10, 11, 111, 112, 113, 13, 14])
assert [face for face, points in legs] == [0, 2, 0]
assert vias == [(11,0), (13,0)]
"""
    root = Path(__file__).resolve().parents[1]
    subprocess.run(
        [interpreter, "-c", script],
        cwd=root,
        env={**os.environ, "PYTHONPATH": str(root)},
        check=True,
        timeout=20,
    )


def test_ground_feedback_uses_only_current_components(monkeypatch):
    import sys
    from types import SimpleNamespace as NS

    scene = crossing()
    scene.u = NS(board=object(), deadline=time.monotonic() + 1)
    scene.ids["plane"] = 3
    scene.anchors[3] = []
    scene.goals = bytearray(scene.size * 2)
    scene.free = bytearray(scene.size * 2)

    def node(name, row):
        return {
            "item": NS(m_Uuid=NS(AsString=lambda: name)),
            "shapes": {0: object()},
            "points": [(41 * scene.step, row * scene.step)],
        }

    graph = {
        "nodes": [node("buffer", 10), node("local_track", 13), node("supply", 61), node("unrelated", 34)],
        "find": lambda i: [0, 0, 2, 3][i],
    }
    monkeypatch.setitem(
        sys.modules, "smilepcb.keyboard_routing.native_graph", NS(copper_graph=lambda *args, **kwargs: graph)
    )
    split = {"net": "plane", "island": ["buffer"], "core": ["supply"]}
    scene.attach_return(split)
    assert set(scene.start[3]) == {10 * scene.w + 41, 13 * scene.w + 41}
    assert scene.goals[61 * scene.w + 41] == 3
    assert scene.goals[34 * scene.w + 41] == 0
    with pytest.raises(ValueError, match="Stale"):
        scene.attach_return(dict(split, core=["local_track"]))
    with pytest.raises(ValueError, match="lost a physical pad"):
        scene.attach_return(dict(split, core=["removed"]))


def test_single_contact_launch_can_start_with_a_via():
    from smilepcb.keyboard_routing.feeder_grid import plans, route

    scene = crossing()
    k = next(iter(scene.start[2]))
    scene.start[2] = {k: [scene.point(k)]}
    scene.free[k + 1] = 255
    scene.no_via[k] = 0
    path = route(scene, 2, 1, time.monotonic() + 2)
    assert path[1] == k + scene.size
    legs, vias = plans(scene, 2, path)
    assert vias[0] == scene.point(k)
    assert all(len(leg) > 1 for _, leg in legs)
