from types import SimpleNamespace
import pytest

from smilepcb.keyboard_routing.retained_field import active_field, directed_links, line_ends, retaining
from smilepcb.stm32.generate import generate_keyboard


def test_led_links_follow_order_and_never_reuse_the_driver_or_reversed_edges():
    initial = directed_links([4,8,7,9], ['in','a','b','c'])
    new = directed_links([8,7,9,4], ['in','a','b','c'])
    assert {initial[k]:new[k] for k in initial.keys() & new.keys()} == {'b':'a','c':'b'}
    assert not initial.keys() & directed_links([9,7,8,4], ['in','a','b','c']).keys()
    with pytest.raises(ValueError):
        directed_links([4,8,4], ['in','a','b'])


def test_keep_only_two_ended_unbranched_paths_on_one_face():
    assert set(line_ends([(1,2),(4,3),(2,3)])) == {1,4}
    assert line_ends([(1,2),(2,3),(3,1)]) is None
    assert line_ends([(1,2),(1,3),(1,4)]) is None
    assert line_ends([(1,2),(3,4),(4,5),(5,3)]) is None
    assert line_ends([(('B',1),('B',2)),(('F',2),('F',3))]) is None


def test_taps_require_an_actual_point_on_the_segment():
    from smilepcb.keyboard_routing.retained_field import on_segment
    assert on_segment((4,1), (0,5), (2,3))
    assert on_segment((0,5), (0,2), (0,2))
    assert not on_segment((4,1), (0,5), (2,2))
    assert not on_segment((4,1), (0,5), (-1,6))


def test_reuse_is_scoped_to_native_owner_even_after_failure():
    board=object()
    candidate=SimpleNamespace(board=board)
    with pytest.raises(RuntimeError):
        with retaining(candidate):
            assert active_field(board) is candidate
            assert active_field(object()) is None
            with retaining(None):
                assert active_field(board) is None
            assert active_field(board) is candidate
            raise RuntimeError()
    assert active_field(board) is None


def test_retention_needs_ordered_corridors_and_boolean_flag():
    for value,reason in [(True, 'Field-first'),(1,'Retain field')]:
        with pytest.raises(ValueError,match=reason):
            generate_keyboard('input', tools_file='t', output='o', controller_source='c', retain_field=value)
