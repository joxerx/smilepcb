from smilepcb.keyboard_layout import PROFILE, parse_layout


def test_ordered_matrix_retains_column_through_staggered_sparse_rows():
    kle = '[["1","2","3","4","5"],[{"x":0.5},"q","w","e","r","t"],[{"x":0.75},"a","s","d","f"]]'
    config = dict(schema=1, name='staggered control', profile=PROFILE,
                  keycodes=['KC_NO'] * 14, rgb=False)
    legacy = parse_layout(kle, config)
    ordered = parse_layout(kle, config, matrix_style='ordered')
    assert [key['matrix'][1] for key in legacy['keys'][-4:]] == [1, 2, 3, 4]
    assert [key['matrix'][1] for key in ordered['keys'][-4:]] == [0, 1, 2, 3]
    assert [key['center_mm'] for key in legacy['keys']] == [key['center_mm'] for key in ordered['keys']]
    assert ordered['cols'] == legacy['cols'] == 5


def test_bank_allocation_prefers_lateral_columns_when_pins_are_equally_accessible():
    from smilepcb.keyboard_routing.bank_geometry import bank_allocation

    banks = {side: [f'{side}{i}' for i in range(2)] for side in ('N', 'E', 'S', 'W')}
    allocation = bank_allocation(banks, {'rows': 2, 'cols': 4},
                                 family_preferences={'cols': ('W', 'E')})
    assert allocation['cols'] == ['E0', 'E1', 'W0', 'W1']
    assert allocation['rows'] in (banks['N'], banks['S'])
