"""Early field selection is advisory and must keep normal admission gates."""
import pytest

from smilepcb.stm32.field_first import Draft, intersects
from smilepcb.stm32.generate import generate_keyboard


def test_segment_clip_checks_diagonal_width_and_point_obstacles():
    box = (0, 0, 10, 10)
    assert not intersects(('n', 'x', -8, 4, 4, -8, 2), box, 0)
    assert intersects(('n', 'x', -8, 4, 4, -8, 2), box, 1)
    assert intersects(('n', '*', 5, 12, 5, 12, 4), box, 0)
    assert not intersects(('n', '*', 5, 13, 5, 13, 4), box, 0)


def test_draft_scores_copper_on_its_own_layer_and_vias_on_both():
    data = [('a', 'B.Cu', -40, 0, -20, 0, 2),
            ('b', 'F.Cu', 20, -1, 21, 1, 2),
            ('link', 'F.Cu', -2, -18, 2, -18, 2),
            ('via', '*', 0, 20, 0, 20, 4)]
    field = Draft(data, {'a','b'}, set(), 1)
    plan = dict(paired_lanes=3, arms=dict(
        W=dict(start=-10, x=-25, top=-3, bottom=3),
        E=dict(start=10, x=25, top=-3, bottom=3)))
    def measure(face, sign):
        return field.evaluate(dict(origin_nm=[0,0], rotation_deg=0), plan,
            face=face, usb=[(1,sign*10),(2,sign*10)], center=(0,0), pitch=3, key_pitch=45)
    assert measure('B.Cu', -1)['crossed'] == dict(W=['a'], E=[], connector=[])
    assert measure('F.Cu', 1)['crossed'] == dict(W=[], E=['b'], connector=['via'])
    assert measure('F.Cu', -1)['score'] < measure('F.Cu', 1)['score']
    plan['paired_lanes'] = 0
    assert measure('B.Cu', 1) is None


def test_unqualified_profile_does_not_run_field_first():
    with pytest.raises(ValueError, match='Field-first'):
        generate_keyboard('input', tools_file='t', output='o', controller_source='c', field_first=True)
    with pytest.raises(ValueError, match='Field-first'):
        generate_keyboard('input', tools_file='t', output='o', controller_source='c',
                          field_first=1, matrix_style='ordered', unified_controller_plan=True,
                          component_corridors=True)


def test_field_does_not_trade_a_full_bank_for_a_clear_edge():
    field = Draft([('n', 'F.Cu', -50, 0, -10, 0, 2)], {'n'}, set(), 1)
    def rate(x, count):
        plan = dict(paired_lanes=count, arms=dict(
            W=dict(start=x-10, x=x-25, top=-3, bottom=3),
            E=dict(start=x+10, x=x+25, top=-3, bottom=3)))
        return field.evaluate(dict(origin_nm=[x,0],rotation_deg=0), plan, face='F.Cu',
                              usb=[(1,10),(2,10)], center=(x,0), pitch=3, key_pitch=45)
    assert rate(0, 5)['score'] < rate(200, 3)['score']
    assert rate(200, 5)['score'] < rate(0, 5)['score']
