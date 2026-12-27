"""The production planner sees dimensions, not board identities."""
from copy import deepcopy
from pathlib import Path

import pytest

from smilepcb.keyboard_routing.spine_plan import LANE, match, plan
from smilepcb.stm32.generate import layout_inputs, generate_keyboard
from smilepcb.keyboard_firmware import write_qmk


def example(name):
    source = Path(__file__).resolve().parents[1]/'smilepcb'/'stm32'/'inputs'/name
    return layout_inputs(source/'layout.kle.json',source/'keyboard.json',matrix_style='ordered')[0]


@pytest.mark.parametrize('name', ['ansi61','compact68'])
def test_ordered_feeders_are_geometry_driven(name, tmp_path):
    original = example(name)
    snapshot = deepcopy(original)
    layout, meta = plan(original)
    assert original == snapshot
    keys = layout['keys']
    matrix = {tuple(k['matrix']) for k in keys}
    assert len(keys) == len(matrix)
    assert {q['column'] for q in meta['banks']} == set(range(layout['cols']))-{meta['middle']}
    pins = layout['gpio']
    signals = [*pins['rows'],*pins['cols'],pins['rgb_data'],pins['rgb_output_enable'],pins['rgb_enable']]
    assert len(signals) == len(set(signals))
    assert set(layout['rgb_order']) == {k['id'] for k in keys}
    assert layout['rgb_order'][:len(meta['rows'][-1])] == meta['rows'][-1]
    for side in (-1,1):
        bank = [n for n in meta['banks'] if n['side']==side]
        for a,b in zip(bank,bank[1:]):
            assert b['column']-a['column']==side
            assert b['y']-a['y'] == pytest.approx(LANE)
            assert side*(b['via_x']-a['via_x'])>0
    original['name'] = 'another board'
    for k in original['keys']:
        x,y = k['center_mm']
        k['center_mm'] = [x+8.625,y+2]
    moved, new = plan(original)
    assert moved['gpio'] == pins
    assert new['center'] == pytest.approx([meta['center'][0]+8.625,meta['center'][1]+2])
    assert new['rows'] == meta['rows']
    cfg = dict(layout=layout,spine_plan=meta,qmk={})
    write_qmk(tmp_path,cfg)
    source = (tmp_path/'qmk/rgb_power.c').read_text()
    for signal in ('rgb_data','rgb_output_enable','rgb_enable'):
        assert 'writePinLow('+pins[signal]+')' in source


def test_reject_rotation_and_blocked_bay():
    a = example('ansi61')
    a['keys'][0]['angle_deg'] = 7
    with pytest.raises(ValueError,match='horizontal'):
        plan(a)
    with pytest.raises(ValueError,match='bay'):
        plan(dict(example('st40-grid48'),rgb=True))


def test_min_cost_match_cannot_invert_or_collapse_lanes():
    assert match([0,5,5.1],[0,2,5,11]) == (0,1,2)
    with pytest.raises(ValueError,match='lanes'):
        match([0,1,2],[0,1])


def test_modes_cannot_silently_discard_inputs(tmp_path):
    with pytest.raises(ValueError,match='controller source'):
        generate_keyboard('unused',tools_file='tools',output=tmp_path,controller_source='existing',spine_first=True)


def test_sparse_function_rank_and_additional_tap():
    layout = deepcopy(example('ansi61'))
    for k in layout['keys']:
        k['center_mm'][1] += 19.05
        k['matrix'][0] += 1
    extra = [deepcopy(k) for k in layout['keys'] if k['matrix'][0] == 1 and k['matrix'][1] % 2 == 0]
    for k in extra:
        k['center_mm'][1] -= 19.05
        k['matrix'][0] = 0
        k['id'] += len(layout['keys'])
    layout['keys'] += extra
    layout['rows'] += 1
    board, spec = plan(layout)
    assert len(spec['taps']) == 5
    pins = board['gpio']
    assert len(set(pins['rows'])) == 6 and not set(pins['rows']).intersection(pins['cols'])
    assert len({tuple(k['matrix']) for k in board['keys']}) == len(board['keys'])


def test_separated_cluster_allocates_overflow_in_pin_order():
    from smilepcb.keyboard_routing.spine_plan import AUX, PITCH
    layout = example('ansi61')
    original = layout['cols']
    template = max((k for k in layout['keys'] if k['matrix'][0] == 0),
                   key=lambda k:k['center_mm'][0])
    for c in range(7):
        k = deepcopy(template)
        k['id'] = len(layout['keys'])+1
        k['size_u'] = [1, 2 if c == 6 else 1]
        k['matrix'] = [0, original+c]
        k['center_mm'][0] += PITCH*(2+c)
        k['center_mm'][1] += (k['size_u'][1]-1)*PITCH/2
        layout['keys'].append(k)
    layout['cols'] += 7
    board, spec = plan(layout)
    pins = board['gpio']
    aux = [n for n in spec['banks'] if n['aux']]
    assert aux and [pins['cols'][n['column']] for n in aux] == list(AUX[:len(aux)])
    assert len(set(pins['cols']+pins['rows'])) == layout['cols']+layout['rows']
    assert len({tuple(k['matrix']) for k in board['keys']}) == len(board['keys'])
    east = [n['y'] for n in spec['banks'] if n['side']==1]
    assert all(b-a >= .33 for a,b in zip(east,east[1:]))


def test_parallel_lanes_slide_before_compressing():
    from smilepcb.keyboard_routing.spine_plan import fit_parallel_lanes
    window = [(0, 2), (0, 2), (0, 2)]
    assert fit_parallel_lanes(.4, .4, .34, window) == pytest.approx((.4, .4))
    assert fit_parallel_lanes(1.5, .4, .34, window) == pytest.approx((1.2, .4))


@pytest.mark.parametrize('offset', [0, 24.61, -11.25])
def test_parallel_lanes_preserve_pitch_across_opposing_obstacles(offset):
    from smilepcb.keyboard_routing.spine_plan import fit_parallel_lanes
    # Lane 1 passes an LED, lane 4 is limited by a stabilizer.
    window = [(-float('inf'), float('inf')) for _ in range(5)]
    window[1] = (offset+.5, float('inf'))
    window[4] = (-float('inf'), offset+1.58)
    origin, step = fit_parallel_lanes(offset+.2, .41, .34, window)
    assert (origin, step) == pytest.approx((offset+.14, .36))
    with pytest.raises(ValueError, match='clearance'):
        fit_parallel_lanes(offset+.2, .41, .37, window)


def test_led_clearance_is_layer_and_span_specific():
    from smilepcb.keyboard_routing.spine_plan import led_floor
    limits = [(0, 1, 15, False), (1, 3, 14, True), (4, 5, 18, True)]
    assert led_floor(limits, .5, 2, .1) == pytest.approx(15.125)
    assert led_floor(limits, .5, 2, .1, front=True) == pytest.approx(14.125)
    assert led_floor(limits, 2, 3.95, .1) == pytest.approx(18.125)
    assert led_floor(limits, 6, 8, .1) == -float('inf')


@pytest.mark.parametrize('name', ['ansi61', 'compact68'])
def test_bottom_population_keeps_banks_and_footprints(name):
    from smilepcb.stm32.spine_cells import compose
    from smilepcb.stm32.single_side import prepare

    cfg = compose(example(name))
    original = deepcopy(cfg)
    prepare(cfg)
    assert cfg['layout'] == original['layout']
    assert cfg['spine_plan'] == {**original['spine_plan'], 'bottom_smt': True}
    for old, new in zip(original['parts'], cfg['parts'], strict=True):
        if old['side'] == 'B.Cu' or old['ref'].startswith(('TP', '#', 'STAB')):
            assert new == old
        else:
            assert new['side'] == 'B.Cu'
            assert new == {**old, **{k: new[k] for k in ('side', 'pcb', 'rotation')}}
    by_ref = {q['ref']: q for q in cfg['parts']}
    assert cfg['rgb_routing']['driver_position_mm'] == pytest.approx([
        a + b for a, b in zip(cfg['spine_plan']['center'], by_ref['R_RGB']['pcb'])
    ])


def test_bottom_population_rejects_obstructions_before_moving_parts():
    from smilepcb.keyboard_routing.spine_plan import SpineUnavailable
    from smilepcb.stm32.spine_cells import compose
    from smilepcb.stm32.single_side import prepare

    cfg = compose(example('ansi61'))
    x, y = cfg['spine_plan']['center']
    # Even a key outside the island can have a stabilizer inside it.
    cfg['layout']['keys'][-1].update(center_mm=[x + 34, y], size_u=[2.25, 1])
    previous = deepcopy(cfg)
    with pytest.raises(SpineUnavailable, match='clearance'):
        prepare(cfg)
    assert cfg == previous


def test_bottom_population_is_relative_to_the_bank_and_not_the_layout_name():
    from smilepcb.stm32.spine_cells import compose
    from smilepcb.stm32.single_side import placement

    cfg = compose(example('ansi61'))
    original, edge = placement(cfg)
    cfg['layout']['name'] = 'custom'
    cfg['layout']['size_mm'][0] += 12
    for k in cfg['layout']['keys']:
        k['center_mm'][0] += 12
    cfg['spine_plan']['center'][0] += 12
    assert placement(cfg) == (original, edge)
    idx = max(b['index'] for b in cfg['spine_plan']['banks'] if b['side'] > 0)
    cfg['spine_plan']['banks'].append(dict(index=idx + 1, side=1))
    new, limit = placement(cfg)
    assert new['U_RGB'][0] > original['U_RGB'][0]
    assert limit > edge


@pytest.mark.parametrize('mode', [
    {'controller_source': 'board.kicad_pcb', 'auto_route': True},
    {'spine_first': True, 'inset_frame': 'case.json'},
])
def test_bottom_smt_never_falls_back_to_dual_side(mode, tmp_path):
    with pytest.raises(ValueError, match='Bottom assembly'):
        generate_keyboard('keys.json', tools_file='tools.json', output=tmp_path / 'out',
                          bottom_smt=True, **mode)
    assert not (tmp_path / 'out').exists()


def test_retry_interrupted_supports_respects_outer_deadline_and_completed_routes():
    from types import SimpleNamespace
    from smilepcb.stm32.single_side import retry_interrupted
    def attempt(net, reason, connected=False):
        return dict(net=net, connected=connected, searches=[dict(search=dict(reason=reason))])
    router = SimpleNamespace(connection_budget_s=3.5, search_budget_s=3, expired=lambda:False,
        graph_diagnostic=dict(attempts=[
            attempt('a', 'search_budget'), attempt('a', 'validation_budget'),
            attempt('b', 'frontier_exhausted'), attempt('c', 'search_budget', True),
            attempt('d', 'expansion_budget'), attempt('e', 'validation_budget')]))
    calls = []
    def route(board, route_engine, nets, refresh_components):
        calls.append(nets)
        assert route_engine is router and refresh_components
        assert (router.connection_budget_s, router.search_budget_s) == (7,6)
        return 2
    assert retry_interrupted(None, router, route) == 2
    assert (router.connection_budget_s, router.search_budget_s) == (3.5,3)
    router.expired = lambda: True
    assert retry_interrupted(None, router, route) == 0
    assert calls == [{'a','e'}]
