from smilepcb.stm32.field_runways import FieldRunways, split_overflow, module_guides


def test_overflow_keeps_both_windows_and_uses_physical_spares():
    arms = {'W': [('a', -4, -1), ('b', -4, 0), ('c', -4, 1)],
            'E': [('d', 4, -1), ('e', 4, 0), ('f', 4, 1)]}
    field = FieldRunways(range(-40, 40, 10), 20, 1, [])
    plan = field.plan((0, 0), arms)
    assert plan['overflow'] == 2
    banks = {'W': list('abc'), 'E': list('def'), 'N': list('ghi'), 'S': list('jk')}
    allocation = split_overflow(plan, banks, 3, 8, set(), set(), 'N')
    assert allocation == dict(rows=list('ghi'), cols=list('abcdefjk'))
    assert split_overflow(plan, banks, 4, 8, set(), set(), 'N') is None
    assert split_overflow(plan, {**banks, 'E': list('ef')}, 3, 8, set(), set(), 'N') is None
    offsets = [(x,y) for bank in arms.values() for _,x,y in bank]
    assert len(module_guides(offsets, 8, 1, 12, allow_spill=True)) == 2


def test_partial_windows_with_one_mixed_edge_and_uncertain_pin():
    plan = dict(arms={'W':dict(pins=['a','b','c']), 'E':dict(pins=['d','e','f'])},overflow=2)
    banks = {'W':list('abc'),'E':list('def'),'N':list('ghij'),'S':['k','l']}
    selection = split_overflow(plan,banks,3,8,{'l'},set(),'N')
    assert len(selection['cols'])==8 and len(selection['rows'])==3
    assert set(selection['rows']).isdisjoint(selection['cols'])
    assert set(selection['cols']+selection['rows'])==set('abcdefghijk')
