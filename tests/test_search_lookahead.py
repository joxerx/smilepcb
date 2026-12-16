from types import SimpleNamespace

import pytest

from smilepcb.keyboard_routing import feeder_budget as fb
from smilepcb.stm32.field_first import Draft, probe_escape
from smilepcb.stm32.generate import generate_keyboard


def test_search_budget_is_local_shared_and_restored():
    router = SimpleNamespace()
    fb.configure(router, 125000)
    assert fb.remaining(router, []) is None
    with fb.planning(True):
        fb.configure(router, 500000)
        coarse = fb.remaining(router, [])
        assert fb.remaining(router, [{'search': {'expanded': 33}}]) == coarse-33
        assert fb.remaining(router, [{'search': {'expanded': coarse}}]) == 0
        fb.configure(router, 125000)
        assert coarse < fb.remaining(router, []) <= 200000
    assert not fb.enabled()


def test_require_alternative_and_no_fine_progress():
    missing = dict(a=1,b=1)
    with fb.planning(True, alternative=True):
        assert fb.stalled(missing, dict(missing))
        assert not fb.stalled(dict(a=2,b=1),missing)
        assert not fb.stalled(dict(a=1),dict(a=1))
        with fb.planning(True):
            assert not fb.stalled(missing,missing)
        assert fb.stalled(missing,missing)
    assert not fb.stalled(missing,missing)


@pytest.mark.parametrize('axis,sign', [(0,1),(0,-1),(1,1),(1,-1)])
def test_probe_finds_lateral_room_without_borrowing_a_via(axis,sign):
    def at(u,v):
        return (v,u*sign) if axis else (u*sign,v)
    def test(*tracks):
        return probe_escape(tracks, {'V'}, 1, axis=axis, sign=sign,
                            start=0,end=100*sign,center=0,radius=12,pitch=5)
    crossing = ('V','B.Cu',*at(50,-40),*at(50,40),2)
    assert test(crossing)['movable']==['V']
    via = ('V','*',*at(50,-10),*at(50,-10),2)
    assert test(via)['lateral_steps'] == 1
    assert not test(('M','B.Cu',*crossing[2:]))['open']


def test_probe_prefers_full_banks_and_only_discounts_movable_supply():
    def rate(net, layer='B.Cu', count=4):
        draft = Draft([(net,layer,-50,20,50,20,2)],{'row'},{'rail'},1)
        draft.lookahead=True
        return draft.evaluate(dict(origin_nm=[0,0],rotation_deg=0),
            dict(paired_lanes=count,arms=dict(W=dict(x=-20,start=-5,top=-5,bottom=5))),
            face='B.Cu',usb=[(0,10),(2,10)],center=(0,0),pitch=3,key_pitch=45)
    clear, soft = rate('row','F.Cu'), rate('rail')
    assert clear['score'] < soft['score']
    assert clear['probe_score'] == soft['probe_score'] < rate('row')['probe_score']
    assert rate('row')['probe_score'] < rate('row','F.Cu',3)['probe_score']


def test_cli_policy_requires_ordered_corridors():
    with pytest.raises(ValueError,match='Field-first'):
        generate_keyboard('input', tools_file='t', output='o', controller_source='c',search_lookahead=True)
    with pytest.raises(ValueError,match='lookahead'):
        generate_keyboard('input', tools_file='t', output='o', controller_source='c',search_lookahead=1)
