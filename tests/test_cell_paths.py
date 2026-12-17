import math

import pytest

from smilepcb.cell_paths import cell_paths
from smilepcb.key_pose import turn


@pytest.mark.parametrize('angle', [-7, 37, 83.5, 177, -90])
@pytest.mark.parametrize('delta', [(4100000, -315000), (0, 1800000), (-2137000, 6220000)])
def test_candidates_stay_in_local_frame(angle, delta):
    a = (110835789, 70295331)
    u, v = turn(*delta, angle)
    b = (a[0] + round(u), a[1] + round(v))
    paths = list(cell_paths(a, b, angle))
    assert any(len(line) >= 5 for line in paths)
    for line in paths:
        assert line[0] == a and line[-1] == b
        for start, end in zip(line, line[1:]):
            dx, dy = turn(end[0] - start[0], end[1] - start[1], -angle)
            assert math.hypot(dx, dy) > 0
            assert min(abs(dx), abs(dy), abs(abs(dx)-abs(dy))) < 3


def test_coincident_pads_need_no_new_copper():
    assert not list(cell_paths((5, 7), (5, 7), 27))


def test_staggered_gap_budget_scales_with_distance_and_is_bounded():
    from smilepcb.keyboard_routing.staggered_row import span_budget
    a = (2_000_000, 6_000_000)
    b = (40_100_000, 6_000_000)
    assert span_budget(a, a) == 3
    assert span_budget(a, b) == span_budget(b, a) == 6
    assert span_budget(a, (2_000_000, 44_100_000)) == 6
    assert span_budget(a, (300_000_000, 50_000_000)) == 10
