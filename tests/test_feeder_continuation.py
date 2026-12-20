from math import sqrt
from time import monotonic

import pytest

from smilepcb.keyboard_routing.bundle_geometry import paths_clear
from smilepcb.keyboard_routing.feeder_continuation import (
    plan, preserves, shared_corners, windows,
)

PITCH = 500_000


def lanes(*, stagger=False, swap=False, mirror=1, count=3):
    rows = []
    for i, net in enumerate(('alpha', 'beta', 'gamma', 'delta', 'epsilon')[:count]):
        y = 5 if stagger and i == 2 else i
        x = 5 + 2*i
        end = i + (4 if stagger else 6)
        pts = [(0, y), (x, y), (x+end-y, end), (70, end)]
        path = [(a*mirror*PITCH, b*PITCH) for a, b in pts]
        if swap:
            path = [(b, a) for a, b in path]
        if i == 1:
            path.reverse()
        rows.append(dict(net=net, layer=17, role='row_access', width=150_000, path=path))
    return rows


def entering(rows, kind):
    return next(w for w in windows(rows)
                if w[0] == kind and all(t.first == 0 for t in w[3])
                and w[3][0].y == 0)


@pytest.mark.parametrize('swap,mirror', [(False, 1), (False, -1), (True, 1), (True, -1)])
def test_delays_departure_without_changing_endpoints(swap, mirror):
    rows = lanes(swap=swap, mirror=mirror)
    window = entering(rows, 0)
    score, paths = plan(window, {}, 150_000, lambda *_: True, monotonic()+3)
    assert score[1] > 45*PITCH
    assert paths_clear(paths, [150_000]*3, 150_000)
    for path, arm in zip(paths, window[3]):
        old = rows[arm.index]['path']
        assert path[0] == old[0] and path[-1] == old[-1]
        assert len(path) <= len(old)


def test_offset_entries_can_rejoin_on_clear_side_only():
    rows = lanes(stagger=True)
    window = entering(rows, 1)

    def above_obstacle(_, path):
        return all(min(a[1], b[1]) >= 3*PITCH or max(a[0], b[0]) <= 18*PITCH
                   for a, b in zip(path, path[1:]))

    score, paths = plan(window, {}, 150_000, above_obstacle, monotonic()+3)
    assert score[1] >= 45*PITCH
    assert all(above_obstacle(None, path) for path in paths)
    assert paths_clear(paths, [150_000]*3, 150_000)
    assert [max((abs(x-u), y) for (x,y),(u,v) in zip(path, path[1:]) if y == v)[1]
            for path in paths] == [4*PITCH, 5*PITCH, 6*PITCH]


def test_declines_blocked_or_incomplete_assembly():
    rows = lanes()
    w = entering(rows, 0)
    assert plan(w, {}, 150_000, lambda i,p: i != 1, monotonic()+2) is None
    assert plan(w, {}, 400_000, lambda *_: True, monotonic()+2) is None
    assert plan(w, {}, 150_000, lambda *_: True, 0) is None
    for attr, value in (('layer', 0), ('role', 'column_access'), ('net', 'beta'), ('width', 125_000)):
        assert not windows([*rows[:2], dict(rows[2], **{attr:value})])


@pytest.mark.parametrize('count', [4, 5])
def test_joint_move_includes_outer_neighbours_or_declines(count):
    rows = lanes(count=count)
    window = entering(rows, 0)
    assert len(window[3]) == count
    assert all(len(group) == count for kind, _, _, group, _, _ in windows(rows) if not kind)
    assert plan(window, {}, 150_000, lambda i,p: i != 0, monotonic()+3) is None
    score, paths = plan(window, {}, 150_000, lambda *_: True, monotonic()+3)
    assert score[1] > 45*PITCH
    assert len(paths) == count and paths_clear(paths, [150_000]*count, 150_000)


def test_unrelated_triples_on_same_pitch_do_not_merge():
    rows = lanes()
    more = [dict(row, net='other'+row['net'], path=[(x,y+20*PITCH) for x,y in row['path']])
            for row in rows]
    found = [g for kind, _, _, g, _, _ in windows(rows+more) if not kind]
    assert found and all(len(group) == 3 for group in found)
    assert all(len({arm.index//3 for arm in group}) == 1 for group in found)


def test_common_turns_cannot_be_traded_for_a_long_straight():
    rows = lanes()
    for i, row in enumerate(rows):
        x = 10*PITCH - round(i*PITCH*(sqrt(2)-1))
        y = i*PITCH
        row['path'] = [(0,y), (x,y), (x+8*PITCH, y+8*PITCH), (55*PITCH,y+8*PITCH)]
    locks = shared_corners(rows)
    assert [len(locks[i]) for i in range(3)] == [2, 2, 2]
    path = rows[0]['path']
    assert preserves(path[::-1], locks[0])
    assert not preserves([*path[:-1], (19*PITCH,8*PITCH)], locks[0])
    assert plan(entering(rows, 0), locks, 150_000, lambda *_: True, monotonic()+2) is None
