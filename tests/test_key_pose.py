import math

import pytest

from smilepcb.keyboard_layout import resolve_layout
from smilepcb.key_pose import led_site, local


def test_rotated_cursor_and_inherited_origin():
    src = '[[{"r":90,"rx":2,"ry":3},"A","B"],["C"]]'
    layout, config = resolve_layout(src, rgb=True)
    assert [k["center_mm"] for k in layout["keys"]] == [
        [28.575, 9.525], [28.575, 28.575], [9.525, 9.525]]
    assert led_site(layout["keys"][0]) == (23.495, 9.525)
    assert layout["size_mm"] == [38.1, 38.1]
    assert resolve_layout(src, config)[0] == layout


def test_staggered_cursor_rows_are_not_electrical_rows():
    src = '[[{"r":353.5,"rx":6},"A"],[{"x":1,"y":-0.8},"B"],[{"y":-0.2},"C"]]'
    layout, _ = resolve_layout(src)
    a, b, c = layout["keys"]
    assert layout["rows"] == layout["cols"] == 2
    assert a["angle_deg"] == b["angle_deg"] == c["angle_deg"] == -6.5
    assert math.dist(a["center_mm"], c["center_mm"]) == pytest.approx(19.05)
    assert math.dist(a["center_mm"], local(a, 3, 4)) == pytest.approx(5)


@pytest.mark.parametrize("text", [
    '[[{"r":-10},"A",{"x":-0.1},"B"]]',
    '[[{"r":false},"A"]]',
    '[[{"r":361},"A"]]',
    '[[{"rx":0,"r":45},"A"],[{"rx":0,"r":50},"B"]]',
    '[[{"r":90,"x":1},"A",{"x":10},"B"]]',
])
def test_bad_rotated_layout(text):
    with pytest.raises(ValueError):
        resolve_layout(text)
