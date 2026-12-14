import math
import time

import pytest

from smilepcb.keyboard_routing.bank_extension import candidates


@pytest.mark.parametrize('sign', [-1, 1])
@pytest.mark.parametrize('vertical', [-1, 1])
def test_common_turn_keeps_normal_pitch_and_pin_order(sign, vertical):
    pitch = 420000
    origin = 45000000
    starts = [(origin + 5*pitch*sign, i*pitch) for i in range(5)]
    # A barrier across the terminal end leaves a one-sided slot.
    def clear(i, a, b):
        return (b[0]-origin)*sign < 24*pitch or vertical*b[1] >= 6*pitch

    paths = candidates(starts, sign, origin, 24*pitch, pitch, clear,
                       deadline=time.monotonic() + 1)
    assert len(paths) == len(starts)
    intercepts = []
    for i, (start, a, b, finish) in paths.items():
        assert start == starts[i] and finish[0] == origin + 24*pitch*sign
        assert start[1] == a[1] and b[1] == finish[1]
        assert sign*(b[0]-a[0]) == vertical*(b[1]-a[1]) > 0
        assert sign*(a[0]-start[0]) > 0 and sign*(finish[0]-b[0]) > 0
        intercepts.append(a[1]-sign*vertical*a[0])
    for a,b in zip(intercepts, intercepts[1:]):
        assert (b-a)/math.sqrt(2) == pytest.approx(pitch, abs=1)


@pytest.mark.parametrize('sign', [-1, 1])
def test_candidates_use_direct_paths_when_clear(sign):
    starts = [(0, y) for y in range(0, 400, 100)]
    paths = candidates(starts, sign, 0, 1000, 100, lambda *_: True,
                       deadline=time.monotonic() + 1)
    assert paths and list(paths) == [0, 1, 2, 3]
    assert all(path == [starts[i], (sign * 1000, starts[i][1])]
               for i, path in paths.items())


@pytest.mark.parametrize('sign', [-1, 1])
def test_candidates_keep_contiguous_subgroup_in_narrow_passage(sign):
    starts = [(0, y) for y in range(0, 500, 100)]

    def clear(i, *_):
        return i in {1, 2, 3}

    paths = candidates(starts, sign, 0, 1000, 100, clear,
                       deadline=time.monotonic() + 1)
    assert paths and set(paths) == {1, 2, 3}


@pytest.mark.parametrize('sign', [-1, 1])
def test_candidates_do_not_join_across_blocked_gap(sign):
    starts = [(0, y) for y in range(0, 500, 100)]

    def clear(i, *_):
        return i in {0, 1, 3, 4}

    assert candidates(starts, sign, 0, 1000, 100, clear,
                      deadline=time.monotonic() + 1) is None


def test_candidates_respect_expired_deadline():
    starts = [(0, y) for y in range(0, 400, 100)]
    assert candidates(starts, 1, 0, 1000, 100, lambda *_: True,
                      deadline=time.monotonic() - 1) is None
