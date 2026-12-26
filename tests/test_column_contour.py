import math

import pytest

from smilepcb.key_pose import turn
from smilepcb.promicro.column_contour import contour


def bank(angles, sign, pitch):
    # Equally spaced switch centers on a polyline, with stagger at the fan.
    x, y = -136., 21.
    ends = {}
    for i, angle in enumerate(angles):
        if i:
            dx, dy = turn(22, 0, (angle+angles[i-1])/2)
            x, y = x+dx, y+dy
        ends[len(angles)-i-1] = dict(angle_deg=sign*angle, size_u=[1,1],
                                     center_mm=(sign*x,y))
    ports = {c:(-pitch*c, y+12+pitch*c) for c in ends}
    return ends, ports


def frame(key, point):
    return turn(*(p-q for p,q in zip(point,key['center_mm'])), -key['angle_deg'])


@pytest.mark.parametrize('angles', [(8,8,8,20,32), (5,14,23), (12,12,19,26), (6,6,6,6)])
@pytest.mark.parametrize('sign', [1,-1])
@pytest.mark.parametrize('pitch', [.51,.57])
def test_parallel_offsets_survive_each_shared_bend(angles, sign, pitch):
    ends, ports = bank(angles,sign,pitch)
    paths = contour(ends,ports,sign,pitch,8.1)
    assert paths.keys() == ends.keys()
    for c,path in paths.items():
        assert path[-1] == ports[c]
        assert frame(ends[c],path[0])[0] == pytest.approx(-3.81)
        assert frame(ends[c],path[1])[1] == pytest.approx(8.1+c*pitch)
        # Every downstream straight has the same normal distance to the
        # neighboring lane, even when the two take different length turns.
        if not c:
            continue
        outer = path[-len(paths[c-1]):]
        inner = paths[c-1]
        for a,b,u,v in zip(outer[1:],outer[2:],inner[1:],inner[2:]):
            angle = math.degrees(math.atan2(b[1]-a[1],b[0]-a[0]))
            for pt in u,v:
                _, gap = turn(pt[0]-a[0],pt[1]-a[1],-angle)
                assert abs(gap) == pytest.approx(pitch)


@pytest.mark.parametrize('sign', [1,-1])
def test_recess_shortens_only_the_branch(sign):
    ends,ports = bank([8,8,8,8],sign,.57)
    original = contour(ends,ports,sign,.57,8.1)
    x,y = ends[2]['center_mm']
    dx,dy = turn(0,-38.1,sign*8)
    ends[2]['center_mm'] = x+dx, y+dy
    after = contour(ends,ports,sign,.57,8.1)
    for c in original:
        assert len(after[c]) == len(original[c])
        for a,b in zip(after[c],original[c]):
            assert a == pytest.approx(b)


@pytest.mark.parametrize('sign', [1,-1])
def test_stagger_is_one_common_diagonal(sign):
    ends,ports = bank([7,7,7,7],sign,.57)
    for i in (3,2):
        x,y = ends[i]['center_mm']
        dx,dy = turn(0,-7,sign*7)
        ends[i]['center_mm'] = x+dx, y+dy
    paths = contour(ends,ports,sign,.57,8.1)
    for c in (3,2):
        u,v = [frame(ends[c],pt) for pt in paths[c][2:4]]
        assert (sign*(v[0]-u[0]), v[1]-u[1]) == pytest.approx((7,7))
    assert len(paths[2]) == len(paths[1])+2


def test_no_partial_plan_when_inverted_or_too_close_to_leds():
    ends,ports = bank([6,12,18,24],1,.57)
    assert contour(ends,ports,1,.57,6.5) is None
    ends[1],ends[2] = ends[2],ends[1]
    assert contour(ends,ports,1,.57,8.1) is None


@pytest.mark.parametrize('sign', [1, -1])
def test_deep_thumb_drop_can_slide_without_splitting_the_bank(sign):
    ends, ports = bank([11] * 5, sign, .57)
    for c in (2, 3, 4):
        x, y = ends[c]['center_mm']
        dx, dy = turn(0, -31, 11 * sign)
        ends[c]['center_mm'] = x + dx, y + dy
    paths = contour(ends, ports, sign, .57, 8.1, shift=sign*1.)
    assert paths and len(paths) == 5
    for c, path in paths.items():
        assert all((b[0] - a[0]) * sign > 0 for a,b in zip(path[1:],path[2:]))
        assert path[-1] == ports[c]
    assert frame(ends[2], paths[2][1])[1] > 8.1 + 2 * .57
