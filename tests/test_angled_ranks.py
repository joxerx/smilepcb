import json

import pytest

from smilepcb.key_pose import turn
from smilepcb.promicro.physical_rows import align_edges
from smilepcb.promicro.profile import design
from smilepcb.promicro.wing_plan import data_path


@pytest.mark.parametrize("direction", [-1, 1])
@pytest.mark.parametrize("pitch", [18.3, 19.05, 23.8125, 38.1])
@pytest.mark.parametrize("rise", [-7.1, -4.7625, -2.8575, -1.5, 0, 2.8575, 4.7625, 7.1])
def test_led_step_follows_actual_pad_offset(pitch, rise, direction):
    path = data_path(pitch, rise, direction)
    assert path[0] == (2.725, 4.43)
    assert path[-1] == (pitch - 2.725, rise + 5.93)
    assert sum(abs(b[1] - a[1]) for a, b in zip(path, path[1:])) == pytest.approx(abs(rise + 1.5))
    for a, b in zip(path, path[1:]):
        assert b[0] > a[0]
        assert a[1] == pytest.approx(b[1]) or b[0] - a[0] == pytest.approx(abs(b[1] - a[1]))


def angled_banks(angle):
    return json.dumps([
        [{"r": angle, "rx": 0, "ry": 0}, "1,2", "0,2", "0,1", "0,0"],
        ["2,2", {"x": 1}, "1,1", "1,0"],
        [{"x": 2}, "2,1", "2,0"],
        [{"r": -angle, "rx": 8, "ry": 0}, "3,0", "3,1", "3,2", "3,3"],
        ["4,0", "4,1", "4,2", "4,3"],
        ["5,0", "5,1", "5,2", "5,3"],
    ])


@pytest.mark.parametrize("angle", [5, 11])
@pytest.mark.parametrize("rgb", [True, False])
def test_physical_rows_are_opt_in_and_match_the_firmware(angle, rgb):
    text = angled_banks(angle)
    codes = ["KC_" + letter for letter in "ABCDEFGHIJKLMNOPQRSTU"]
    original = design(text, codes, rgb=rgb)
    cfg = design(text, codes, rgb=rgb, physical_rows=True)
    layout = cfg["layout"]
    pairs = [k["matrix"] for k in layout["keys"]]
    assert len(set(map(tuple, pairs))) == len(codes)
    assert [k["matrix"] for k in cfg["qmk"]["layouts"]["LAYOUT"]["layout"]] == pairs
    assert [k["keycode"] for k in layout["keys"]] == codes
    assert cfg["spine_plan"]["center"] == original["spine_plan"]["center"]
    assert cfg["spine_plan"]["rows"][:3] == [[1, 2, 3, 4], [5, 6, 7], [8, 9]]
    parts = {p["ref"]: p for p in cfg["parts"]}
    for old, new in zip(original["layout"]["keys"], layout["keys"]):
        i = old["id"]
        assert old["matrix"] == list(map(int, old["label"].split(",")))
        assert old["label"] == new["label"] and old["center_mm"] == new["center_mm"]
        assert new["matrix"] == {1: [0, 3], 5: [1, 3]}.get(i, old["matrix"])
        r, c = new["matrix"]
        assert parts[f"SW{i}"]["nets"]["1"] == f"COL{c}"
        assert parts[f"D{i}"]["nets"]["2"] == f"ROW{r}"
    if rgb:
        order = layout["rgb_order"]
        assert sorted(order) == list(range(1, len(codes) + 1))
        assert [k["matrix"] for k in cfg["qmk"]["rgb_matrix"]["layout"]] == [
            pairs[i - 1] for i in order]
    else:
        assert layout["rgb_order"] == [] and "U_SCAN" not in parts


def edge_geometry(angle, side):
    return [dict(angle_deg=angle, center_mm=turn(side * x * 19.05, y * 19.05, angle))
            for x, y in [(4, 0), (3, 0), (2, 0), (3, 1), (2, 1)]]


@pytest.mark.parametrize("side", [-1, 1])
@pytest.mark.parametrize("angle", [-12, 9])
@pytest.mark.parametrize("step", [-1, 1])
def test_outer_column_follows_the_bank_pin_order(angle, side, step):
    keys = edge_geometry(angle, side)
    pairs = [(1, 3 + 2 * step), (0, 3 + step), (0, 3), (1, 3 + step), (1, 3)]
    assert align_edges(keys, pairs, 0) == [(0, 3 + 2 * step), *pairs[1:]]


def test_pressure_on_decoder_rejects_layout_without_overwriting_inner_keys():
    pairs = [(1, 7), (0, 7), (0, 6), (1, 6), (1, 5)]
    with pytest.raises(ValueError, match="free outer column"):
        align_edges(edge_geometry(8, -1), pairs, 0)


def test_already_aligned_and_separately_rotated_keys_keep_their_assignments():
    keys = edge_geometry(7, 1)
    aligned = [(0, 2), (0, 1), (0, 0), (1, 1), (1, 0)]
    assert align_edges(keys, aligned, 0) == aligned
    keys[0]["angle_deg"] = 17
    labeled = [(1, 2), *aligned[1:]]
    assert align_edges(keys, labeled, 0) == labeled


def test_physical_rows_require_two_tilted_labeled_banks():
    with pytest.raises(ValueError, match="explicit row,column"):
        design(angled_banks(5).replace("0,0", "A"), physical_rows=True)
    with pytest.raises(ValueError, match="tilted banks"):
        design(json.dumps([["A", "B", {"x": 3}, "C", "D"]] * 3), physical_rows=True)


def test_different_thumb_axis_cannot_mask_a_valid_target():
    keys = edge_geometry(7, -1)
    keys.append(dict(angle_deg=24, center_mm=turn(-3.4 * 19.05, 19.05, 7)))
    pairs = [(1, 2), (0, 1), (0, 0), (1, 1), (1, 0), (0, 2)]
    assert align_edges(keys, pairs, 0) == [(0, 3), *pairs[1:]]


def test_physical_rows_flag_is_independent_of_rgb():
    from argparse import ArgumentParser
    from smilepcb.promicro.__main__ import arguments

    parser = ArgumentParser()
    arguments(parser)
    options = ["--kle", "input.json", "--output", "out", "--tools", "tools.json"]
    assert not parser.parse_args(options).physical_rows
    for mode in ([], ["--rgb"]):
        parsed = parser.parse_args(options + mode + ["--physical-rows"])
        assert parsed.physical_rows and parsed.rgb is bool(mode)


def fan_pair(angle, delta, pitch=21):
    a = dict(angle_deg=angle, center_mm=(23, 61))
    x, y = turn(pitch, 0, angle + delta / 2)
    return a, dict(angle_deg=angle + delta, center_mm=(23+x, 61+y))


@pytest.mark.parametrize("sign", [-1, 1])
@pytest.mark.parametrize("angle,delta", [(-37, 10), (14, -12), (3, 17), (351, 21), (21, -6)])
def test_fan_uses_common_corner_and_tangent_pad_entries(sign, angle, delta):
    from math import dist
    from smilepcb.key_pose import local
    from smilepcb.promicro.wing_plan import fan_paths

    a, b = fan_pair(angle, delta)
    row, supply, data = fan_paths(a, b, sign)
    height = 7.65 if sign > 0 else 3.07

    def vector(first, last, rotation):
        return turn(last[0]-first[0], last[1]-first[1], -rotation)

    for path in row, supply, data:
        for start, end, key in [(path[0], path[1], a), (path[-2], path[-1], b)]:
            dx, dy = vector(start, end, key["angle_deg"])
            assert dx > 0 and abs(dy) < 2e-6
    assert row[0] == local(a, 3.16, 2.39) and row[-1] == local(b, 3.16, 2.39)
    assert data[0] == local(a, 2.725, 4.43) and data[-1] == local(b, -2.725, 5.93)
    assert supply[0] == local(a, sign * 2.725, height)
    assert supply[-1] == local(b, sign * 2.725, height)
    x, y = vector(row[1], supply[1], angle + delta / 2)
    assert abs(x) < 2e-6 and y > 0
    dx, dy = vector(data[1], data[2], min(angle, angle + delta))
    assert dx == pytest.approx(dy, abs=2e-6) and dx > 0
    assert sum(dist(p, q) for p, q in zip(data, data[1:])) < dist(data[0], data[-1]) + 1.5


def test_unsuitable_fan_leaves_room_for_the_channel_solver():
    from smilepcb.promicro.wing_plan import fan_paths

    for pair in [fan_pair(5, 0), fan_pair(10, 55), fan_pair(10, 8, 39)]:
        assert fan_paths(*pair, 1) is None
    a, b = fan_pair(5, 10)
    b["center_mm"] = (b["center_mm"][0], b["center_mm"][1] + 4)
    assert fan_paths(a, b, 1) is None


@pytest.mark.parametrize("tilt", [-8, 12])
@pytest.mark.parametrize("step", [-10, 10])
def test_staggered_gap_checks_neighbor_envelopes(tilt, step):
    from smilepcb.promicro.wing_plan import clear_rank_gap

    def key(i, x, y):
        return dict(id=i, center_mm=turn(x, y, tilt), angle_deg=tilt, size_u=[1, 1])

    a, b = key(1, 0, 0), key(2, 45, step)
    assert clear_rank_gap(a, b, 45, step, [a, b, key(3, 22, -35)])
    assert not clear_rank_gap(a, b, 45, step, [a, b, key(3, 22, step/2)])
    assert not clear_rank_gap(a, b, 26, step, [a, b])
    wide = dict(key(4, 66, step/2), size_u=[2.75, 1], angle_deg=tilt + 25)
    assert not clear_rank_gap(a, b, 45, step, [a, b, wide])


@pytest.mark.parametrize('direction', [-1, 1])
@pytest.mark.parametrize('step', [6.6, 7.1])
def test_downward_led_diagonal_clears_capacitor_return(direction, step):
    import math
    span = 19.05
    _, a, b, _ = data_path(span, step, direction)
    via = (6.34, 5.93) if direction > 0 else (span - 6.34, step + 4.43)
    gap = abs((via[0] - a[0]) - (via[1] - a[1])) / math.sqrt(2)
    assert gap >= .25 + .15 + .09
