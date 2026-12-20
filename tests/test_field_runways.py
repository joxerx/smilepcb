from smilepcb.stm32.field_runways import FieldRunways, choose_columns


def test_early_module_guards_follow_pin_coordinates_on_either_layer():
    from smilepcb.stm32.field_runways import module_reservations
    pads = [(-2,-4),(-1,-4),(0,-4),(0,4),(1,4),(-4,-1),(4,1)]
    records=module_reservations(pads,5,(20,20),2,11,3)
    assert len(records)==5 and {r['layer'] for r in records}=={2}
    assert {r['path'][1] for r in records}=={(18,9),(19,9),(20,9),(20,31),(21,31)}
    assert all(r['width_nm']==3 for r in records)


def test_near_an_edge_usb_should_face_toward_available_board_area():
    from smilepcb.stm32.field_runways import connector_shortfall
    assert connector_shortfall((20,90),(0,4),(0,0,100,100),19) == 9
    assert connector_shortfall((20,90),(0,-4),(0,0,100,100),19) == 0
    assert connector_shortfall((20,90),(-4,1),(0,0,100,100),19) == 0


def test_back_side_stabilizer_never_loses_native_courtyard():
    from smilepcb.stm32.field_runways import courtyard_layers
    assert 2 in courtyard_layers(True,2,0)
    assert 0 in courtyard_layers(True,2,0)
    assert courtyard_layers(False,2,0)==(2,)


def test_unclaimed_witnessed_edge_can_carry_rows_without_splitting_columns():
    from smilepcb.stm32.field_runways import spare_row_banks
    banks={'N':['a','b'],'W':['c','d','e','f','g','h'],'E':['i','j','k']}
    columns=['d','e','g','i','j']
    available=spare_row_banks(banks,columns,{'k'})
    assert available=={'N':['a','b'],'W':['c','h'],'E':[]}
    assert not set(columns).intersection(g for pins in available.values() for g in pins)


def test_supply_support_near_its_sources_without_a_ref_or_net_name_recipe():
    from smilepcb.stm32.field_runways import supply_origin
    contacts = [('GND',(-200,0)),('+A',(-10,1)),('+B',(10,1)),('+B',(8,3))]
    assert supply_origin([('GND',(0,0))],contacts,(-100,0)) == ((-100,0),[])
    assert supply_origin([('+B',(2,1))],contacts,(-100,0)) == ((6,2),['+B'])
    assert supply_origin([('+B',(2,1)),('+A',(-2,1)),('+B',(2,1))],
                         list(reversed(contacts)),(-100,0)) == ((-1,1),['+A','+B'])


def test_minor_loss_of_reach_beats_an_excessive_pin_shortage():
    arms = {'W': [('a', -4, -1), ('b', -4, 0), ('c', -4, 1)],
            'E': [('d', 4, -1), ('e', 4, 0), ('f', 4, 1)]}
    study = FieldRunways([-23,-10,10,23], 20, 1, [(13, -3, 15, 3)])
    center = study.plan((0,0),arms)
    edge = study.plan((70,6),arms)
    assert center['score'] < edge['score']


def test_module_guides_face_the_denser_pair_and_preserve_column_capacity():
    from smilepcb.stm32.field_runways import module_guides
    pads = [(-2, -4), (-1, -4), (0, -4), (0, 4), (1, 4),
            (-4, -1), (4, 1)]
    guides = module_guides(pads, 5, 1, 12)
    assert guides == [(-3, -12, 1, -4), (-1, 4, 2, 12)]
    assert module_guides([(y,x) for x,y in pads], 5, 1, 12) == [
        (-12, -3, -4, 1), (4, -1, 12, 2)]
    assert module_guides(pads, 6, 1, 12) == []


def test_two_corridors_take_precedence_over_extra_room_on_one_side():
    arms = {'W': [('a', -4, -1), ('b', -4, 0), ('c', -4, 1)],
            'E': [('d', 4, -1), ('e', 4, 0), ('f', 4, 1)]}
    study = FieldRunways([-23, -10, 10, 23], 20, 1, [(8, -3, 10, 3)])
    blocked = study.plan((0, 0), arms)
    open_pair = study.plan((0, 6), arms)
    assert open_pair['score'] < blocked['score']
    assert len(open_pair['arms']['W']['pins']) == len(open_pair['arms']['E']['pins']) == 2
    assert open_pair['arms']['W']['x'] < 0 < open_pair['arms']['E']['x']


def test_window_skips_a_blocked_edge_pin_and_uses_physical_order():
    study = FieldRunways([-20, -12, 12, 20], 16, 1, [(6, -2, 9, -1)])
    arms = {'W': [('a', -4, 0), ('b', -4, 1)],
            'E': [('d', 4, -1), ('e', 4, 0), ('f', 4, 1)]}
    plan = study.plan((0, 0), arms)
    assert choose_columns(plan, {'W': ['a','b'], 'E': ['d','e','f']}, 4) == ['a','b','e','f']
    assert choose_columns(plan, {'W': ['a','b'], 'E': ['d','f']}, 4) is None
    assert choose_columns(plan, {'W': ['a','b'], 'E': ['d','e','f']}, 5) is None


def test_inadequate_combined_capacity_leaves_legacy_assignment_available():
    study = FieldRunways([-20, -12, 12, 20], 16, 1, [])
    assert study.plan((0, 0), {'W': [('a', -4, 0)], 'E': []}) is None


def test_planned_physical_pins_are_used_in_the_model_and_firmware():
    from smilepcb.controller_gpio import assign_matrix_gpio
    names = ['A0','A1','A2','A3','A4','A5','A6']
    numbers = {pin: str(i+1) for i,pin in enumerate(names)}
    gpio = dict(rows=['A0'], cols=names[1:5])
    nets = dict(zip(numbers.values(), ['row','west','west2','east','east2','NC_6','NC_7']))
    plan = dict(arms={'W':dict(pins=['A2','A3']), 'E':dict(pins=['A5','A6'])})
    cfg = dict(layout=dict(matrix_style='ordered', gpio=gpio), mcu_gpio_pads=numbers,
               parts=[dict(ref='U_MCU',nets=nets)], qmk=dict(matrix_pins=gpio), field_runways=plan)
    positions = dict(zip(names, [(0,-4),(-4,-1),(-4,0),(-4,1),(4,-1),(4,0),(4,1)]))
    targets = dict(row=(0,-8),west=(-18,5),west2=(-9,5),east=(9,5),east2=(18,5))
    updated, report = assign_matrix_gpio(cfg,positions,targets,matrix_center_x=0,
                                          banks=dict(W=names[1:4], E=names[4:], N=['A0']))
    assert updated['qmk']['matrix_pins']['cols'] == ['A2','A3','A5','A6']
    assert updated['layout']['gpio'] == updated['qmk']['matrix_pins']
    assert report['assignment']['east'] == 'A5'


def test_pair_launch_stops_at_obstacle_on_either_lane_in_all_directions():
    # Coordinates are already expanded for the track width and clearance.
    trial = FieldRunways([0], 20, 1, [(8, 0, 10, 4), (0, 15, 2, 20)])
    assert trial.pair_reach((0,0), [(4,-1),(4,1)]) == 4
    assert trial.pair_reach((20,0), [(-4,1),(-4,-1)]) == 6
    assert trial.pair_reach((0,9), [(-1,4),(1,4)]) == 2
    assert trial.pair_reach((0,28), [(1,-4),(-1,-4)]) == 4
    assert trial.pair_reach((0,-4), [(4,-1),(4,1)]) == 10
    assert trial.pair_reach((4,1), [(4,-1),(4,1)]) == 0


def test_retry_values_columns_beyond_both_launches_not_empty_edge_space():
    field = FieldRunways([0,20,40,60,80,100],20,1,[])
    banks = {s: [(str(i),dx,i) for i in range(3)] for s,dx in [('W',-4),('E',4)]}
    center = field.plan((50,0),banks)
    edge = field.plan((90,0),banks)
    assert center['arms']['E']['reach'] == edge['arms']['E']['reach']
    assert field.paired_lanes(center) == 2
    assert field.paired_lanes(edge) == 0
    assert field.paired_lanes(field.plan((10,0),banks)) == 0
    assert field.paired_lanes(dict(center,overflow=1)) == 0
    center['arms']['E']['x'] = center['arms']['E']['start']
    assert field.paired_lanes(center) == 0


def test_bypass_preference_tracks_its_own_pin_on_shared_rails():
    from smilepcb.stm32.field_runways import bypass_origin
    pads = [('+3V3', (50, -20)), ('GND', (-50, 20))]
    targets = {('U_MCU', '9'): ('+3V3', (10, 90)),
               ('U_MCU', '36'): ('+3V3', (-50, 110)),
               ('U_REG', '5'): ('+3V3', (200, 400)),
               ('U_RGB', '5'): ('+5V', (30, 60))}
    assert bypass_origin('C_VDDA_BULK', pads, targets) == ((-40, 110), ['+3V3'])
    assert bypass_origin('C_IO2_BULK', pads, targets) == ((-100, 130), ['+3V3'])
    assert bypass_origin('C_OUT', pads, targets) == ((150, 420), ['+3V3'])
    assert bypass_origin('C_RGB_BUF', [('+5V', (5, 6))], targets) == ((25, 54), ['+5V'])
    assert bypass_origin('C_RGB_BUF', pads, targets) is None
    assert bypass_origin('C_RGB_CT', pads, targets) is None
    assert bypass_origin('C_OUT', pads, {}) is None
