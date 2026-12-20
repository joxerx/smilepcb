"""One stagger, one diagonal whenever the full vertical run is clear."""
import pytest
from smilepcb.keyboard_routing.field_geometry import column_paths, column_rank


@pytest.mark.parametrize('delta', [2381250, 4762500, 9525000, -2381250, -4762500, -9525000])
def test_stagger_is_mirror_and_traversal_invariant(delta):
    a = (11000000, -7000000)
    b = (a[0]+delta, a[1]+19050000)
    expected = [a, (a[0], b[1]-abs(delta)), b]
    assert min(column_paths(a, b), key=column_rank) == expected
    assert min(column_paths(b, a), key=column_rank) == expected[::-1]


def test_equal_length_dogleg_yields_to_one_bend_even_with_reversed_input_order():
    corner = [(0, 0), (0, 14287500), (4762500, 19050000)]
    split = [(0, 0), (0, 3571875), (356250, 3928125), (356250, 11071875),
             (4762500, 15478125), (4762500, 19050000)]
    assert column_rank(corner) < column_rank(split)
    assert column_rank(corner) == column_rank(corner[::-1])


def test_centered_transition_after_both_single_corner_exits_blocked():
    a, b = (0, 0), (4000000, 18000000)
    paths = column_paths(a,b)
    legal = [line for line in paths if line[1][0]==a[0] and line[-2][0]==b[0]]
    assert min(legal, key=column_rank)==[a,(0,7000000),(4000000,11000000),b]
    # Do not discard the two-diagonal family: it may be the only legal exit.
    assert any(len(line)>4 for line in legal)


def test_one_nanometre_detour_is_not_a_length_tie():
    shortest=[(0,0),(0,1),(1,2),(1,8),(3,10)]
    detour=[(0,0),(-1,1),(-1,6),(3,10)]
    assert column_rank(shortest) < column_rank(detour)
