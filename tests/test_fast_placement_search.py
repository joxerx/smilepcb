"""Placement speedups must preserve the pose order, feasibility and ranking."""
from itertools import chain
from random import Random
from types import SimpleNamespace

import pytest

from smilepcb.stm32.core_pose_geometry import packing_batches
from smilepcb.stm32.core_pose_native import _NativePoseOracle


@pytest.mark.parametrize('size,preferred', [
    ((0, 0), (0, 0)),
    ((14_500_000, 32_000_000), (5_250_000, 12_500_000)),
    ((37_490_000, 24_999_999), (-700_000, 41_123_456)),
    ((50_500_000, 50_500_000), (30_100_000, 30_750_000)),
])
def test_same_grid_order_and_rotation_batches(size, preferred):
    w, h = size
    reference = sorted((abs(x-preferred[0])+abs(y-preferred[1]), x, y)
                       for y in range(0, h+1, 500000) for x in range(0, w+1, 500000))
    batches = list(packing_batches(w, h, preferred))
    assert all(len(batch) == 1024 for batch in batches[:-1])
    assert 0 < len(batches[-1]) <= 1024
    assert list(chain.from_iterable(batches)) == reference


def feature(box, face=0, kind='pad', gap=0):
    return dict(box=list(box), layer=face, kind=kind, gap_nm=gap)


def scene(core, fixed, *, angle=0, contains=lambda point: True):
    o = _NativePoseOracle.__new__(_NativePoseOracle)
    o.core, o.fixed = core, fixed
    o.depth, o.cell_nm = 2, 10
    o.baseline = dict(origin_nm=[0, 0], rotation_deg=angle)
    o.bounds = [-100, -90, 120, 110]
    o.p = SimpleNamespace(VECTOR2I=lambda x, y: (x, y))
    o.material = SimpleNamespace(Contains=contains)
    o.rows, o.columns = {}, {}
    margin = max(q['gap_nm'] for q in core)
    for i, f in enumerate(fixed):
        a,b,c,d = f['box']
        gap = max(margin, f['gap_nm'])
        for lo,hi,bins in ((a,c,o.columns), (b,d,o.rows)):
            for j in range((lo-gap)//o.cell_nm, (hi+gap)//o.cell_nm+1):
                bins.setdefault(j, set()).add(i)
    return o


def check(o, x=0, y=0, angle=0):
    pose = dict(origin_nm=[x, y], rotation_deg=angle)
    fast, full = o.candidate(pose), o(pose)
    assert fast['legal'] == full['legal']
    if full['legal']:
        for name in ('side_space_nm', 'bank_headroom_nm', 'adverse_departures'):
            assert fast[name] == full[name]
    return fast


def test_far_obstacle_outside_local_window_limits_side_space():
    o = scene([feature((-3,-3,3,3))], [feature((62,-2,70,2), gap=5)])
    assert check(o)['side_space_nm']['right'] == 54


def test_separate_islands_do_not_close_a_valid_passage_and_holes_cross_layers():
    core = [feature((-9,-3,-5,3), kind='body'), feature((5,-3,9,3), kind='body')]
    o = scene(core, [feature((-2,-2,2,2), face=2, kind='hole')])
    assert check(o)['legal']
    assert not check(o, 3)['legal']
    assert check(o, 3, angle=90)['legal']
    assert not check(scene(core, [], contains=lambda p: p != (0,0)))['legal']


def test_clearance_touch_and_opposite_layer_have_the_same_verdict():
    core = [feature((0,0,3,4), gap=5)]
    assert not check(scene(core, [feature((8,1,9,2))]))['legal']
    assert check(scene(core, [feature((8,1,9,2), face=2)]))['legal']
    assert not check(scene(core, [feature((12,1,14,2), gap=9)]))['legal']


def test_repeated_rotations_match_full_scan_in_mixed_geometry():
    rng = Random(9231)
    def item(size):
        x,y = (rng.randint(-size, size) for _ in range(2))
        return feature((x,y,x+rng.randint(1,6),y+rng.randint(1,6)),
                       rng.choice([0,2]), rng.choice(['pad','body','edge','hole']), rng.randint(0,4))
    core, fixed = [item(8) for _ in range(7)], [item(90) for _ in range(78)]
    o = scene(core, fixed, angle=270)
    verdicts = {check(o, rng.randint(-101,110), rng.randint(-98,100), angle)['legal']
                for _ in range(50) for angle in (0,90,180,270)}
    assert verdicts == {True, False}
    assert len(o._templates) == 4
    with pytest.raises(TimeoutError):
        o.candidate(o.baseline, deadline=0)
