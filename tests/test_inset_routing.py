"""Dense RGB grids keep their native outline when a controller bay is absent."""
from copy import deepcopy
import json

import pytest

from smilepcb.keyboard_layout import parse_layout
from smilepcb.keyboard_routing.spine_plan import NoControllerBay, SpineUnavailable, PITCH
from smilepcb.stm32.frame import fit_frame
from smilepcb.stm32.spine_cells import compose


def grid(rows, cols, wide=()):
    bottom = []
    x = 0
    while x < cols:
        if x in wide:
            bottom.append({'w': 2})
            x += 1
        bottom.append('A')
        x += 1
    kle = [['A'] * cols for _ in range(rows - 1)] + [bottom]
    config = dict(schema=1, name='test', profile='stm32f072-mx-mini-e-udb-c5',
                  rgb=True, keycodes=['KC_A'] * (rows * cols - len(wide)))
    return parse_layout(json.dumps(kle), config, matrix_style='ordered')


@pytest.mark.parametrize('r,c,wide', [
    (3, 10, ()), (4, 10, ()), (4, 11, ()), (4, 12, ()),
    (4, 12, (5,)), (4, 12, (3, 7)),
])
def test_split(r, c, wide):
    model = grid(r, c, wide)
    original = deepcopy(model)
    with pytest.raises(NoControllerBay):
        compose(model)
    cfg = compose(model, inset_bay=True)
    spec = cfg['spine_plan']
    assert model == original and spec['inset']
    assert cfg['outline'][2] == pytest.approx((c*PITCH + 2, r*PITCH + 2))
    keys = cfg['layout']['keys']
    assert [k['center_mm'] for k in keys] == [k['center_mm'] for k in original['keys']]
    assert len({tuple(k['matrix']) for k in keys}) == len(keys)
    assert sorted(cfg['layout']['rgb_order']) == list(range(1, len(keys)+1))
    parts = {p['ref']:p for p in cfg['parts']}
    assert parts['U_MCU']['side'] == parts['J_UDB']['side'] == 'B.Cu'
    assert len([p for p in parts if p.startswith('STAB')]) == len(wide)
    assert all(k['size_u'][0] == 1 for k in keys if k['id'] in spec['local_led'])
    gpio = cfg['layout']['gpio']
    pins = gpio['cols'] + gpio['rows'] + [gpio['rgb_data'], gpio['rgb_enable'], gpio['rgb_output_enable']]
    assert len(set(pins)) == r+c+3
    assert {q['column'] for q in spec['banks']} == set(range(c)) - {spec['middle']}
    for side in (-1, 1):
        lanes = [b['y'] for b in spec['banks'] if b['side'] == side]
        assert lanes and all(y-x == pytest.approx(spec['pitch']) for x, y in zip(lanes, lanes[1:]))


def test_reject_stagger_or_missing_connector_gap():
    model = grid(4, 12)
    model['keys'][4]['center_mm'][0] += .2
    with pytest.raises(SpineUnavailable):
        compose(model, inset_bay=True)
    with pytest.raises(SpineUnavailable):
        compose(grid(4, 12, (0, 2, 4, 6, 8, 10)), inset_bay=True)
    with pytest.raises(SpineUnavailable):
        compose(grid(4, 15), inset_bay=True)


def test_frame_uses_switch_coordinates_and_preserves_every_cut():
    cfg = compose(grid(4, 12), inset_bay=True)
    before = deepcopy(cfg['layout'])
    coords = sorted([round(x-PITCH/2, 6) for x in k['center_mm']] for k in before['keys'])
    corners = [(-9, -9), (218, -9), (218, 66), (-9, 66)]
    frame = dict(grid=coords, cuts=list(zip(corners, corners[1:] + corners[:1])))
    fit_frame(cfg, frame)
    assert cfg['layout'] == before
    for actual, expected in zip(cfg['spine_plan']['cuts'], frame['cuts'], strict=True):
        for point, ref in zip(actual, expected):
            assert point == pytest.approx([v+PITCH/2 for v in ref])
    frame['grid'][1][0] += .001
    with pytest.raises(SpineUnavailable):
        fit_frame(cfg, frame)
