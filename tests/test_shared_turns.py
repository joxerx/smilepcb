from math import dist, sqrt

import pytest

from smilepcb.keyboard_routing.shared_turns import groups, proposals


def example(axis=0, sign=1):
    rows = []
    for i in range(4):
        y = 500000*i
        x = 4200000 + 300000*i
        path = [(0, y), (x, y), (x+1500000, y+1500000), (9900000, y+1500000)]
        if i == 2:
            path[1:3] = [(x, y), (x+500000, y+500000), (x+500000, y+1000000),
                         (x+1000000, y+1500000)]
        path = [(b*sign, a) if axis else (a, b*sign) for a, b in path]
        rows.append(dict(net=f'n{i}', role='row_access', width=150000, layer=0,
                         path=path[::-1] if i % 2 else path))
    return rows


@pytest.mark.parametrize('axis', (0, 1))
@pytest.mark.parametrize('sign', (-1, 1))
def test_one_turn_preserves_normal_pitch_and_fixed_terminals(axis, sign):
    rows = example(axis, sign)
    group, = groups(rows)
    paths = next(proposals(group, rows, 170000))
    normals = []
    for path, span in zip(paths, group):
        old = rows[span.index]['path']
        assert path[0] == old[0] and path[-1] == old[-1]
        assert len(path) == 4
        assert sum(dist(a, b) for a, b in zip(path, path[1:])) <= (
            sum(dist(a, b) for a, b in zip(old, old[1:])) + 1)
        normals.append((path[1][1-axis] - sign*path[1][axis])/sqrt(2))
        rows[span.index]['path'] = path
    for a, b in zip(normals, normals[1:]):
        assert abs(b-a-500000) <= 1
    # Once aligned there is no incentive to slide back and forth.
    assert not list(proposals(next(groups(rows)), rows, 170000))


def test_never_mix_sides_roles_or_two_branches_of_one_net():
    for change in (dict(net='n2'), dict(role='column_access'), dict(layer=1),
                   dict(width=200000)):
        rows = example()
        rows[1].update(change)
        assert not list(groups(rows))
    rows = example()
    assert not list(proposals(next(groups(rows)), rows, 400000))


def test_pair_with_different_offsets_aligns_on_the_common_exit():
    rows = [dict(net=f'x{i}', role='column_access', layer=31, width=150000,
                 path=[(0,i*1000000), (3000000+i*500000,i*1000000),
                       (6000000,3000000+i*500000), (9000000,3000000+i*500000)])
            for i in range(2)]
    group = next(groups(rows, pairs=True))
    paths = next(proposals(group, rows, 170000))
    normals = [(q[1][1]-q[1][0])/sqrt(2) for q in paths]
    assert abs(abs(normals[1]-normals[0])-500000)<=1
    for q,s in zip(paths, group):
        assert q[0]==rows[s.index]['path'][0] and q[-1]==rows[s.index]['path'][-1]


def test_opposite_views_of_same_bend_claim_same_slot():
    rows = example()
    forward = next(groups(rows))
    reverse = next(groups(rows, pairs=True))
    assert forward[0].mirror != reverse[0].mirror
    assert {s.bend_key(rows) for s in forward} == {s.bend_key(rows) for s in reverse}
