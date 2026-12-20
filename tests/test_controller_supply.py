"""Supply-domain and buffer pinouts must survive both placement strategies."""
import json
from pathlib import Path

import pytest

from smilepcb.keyboard_layout import parse_layout
from smilepcb.stm32.spine_cells import compose


@pytest.mark.parametrize('inset', [False, True])
def test_power_groups(inset):
    if inset:
        kle = json.dumps([['A'] * 11 for _ in range(4)])
        config = dict(schema=1, name='test', profile='stm32f072-mx-mini-e-udb-c5',
                      rgb=True, keycodes=['KC_A'] * 44)
    else:
        directory = Path(__file__).resolve().parents[1] / 'smilepcb/stm32/inputs/ansi61'
        kle = (directory / 'layout.kle.json').read_text()
        config = json.loads((directory / 'keyboard.json').read_text())
    model = parse_layout(kle, config, matrix_style='ordered')
    cfg = compose(model, inset_bay=inset)
    parts = {p['ref']: p for p in cfg['parts']}
    assert len(parts) == len(cfg['parts'])

    def pins(ref, *nets):
        assert parts[ref]['nets'] == dict(zip(map(str, range(1, len(nets)+1)), nets))

    mcu = parts['U_MCU']['nets']
    assert {k for k, net in mcu.items() if net == '+3V3'} == {'1', '9', '24', '36', '48'}
    assert {k for k, net in mcu.items() if net == 'GND'} == {'8', '23', '35', '47'}
    for ref, value in {
        'C_VDD1': '100nF', 'C_VDD2': '100nF', 'C_BULK': '4.7uF',
        'C_IO2': '100nF', 'C_IO2_BULK': '4.7uF', 'C_VDDA': '10nF',
        'C_VDDA_BULK': '1uF', 'C_VBAT': '100nF', 'C_OUT': '1uF',
    }.items():
        pins(ref, '+3V3', 'GND')
        assert parts[ref]['value'] == value
        if inset and value == '4.7uF':
            assert '0603' in parts[ref]['footprint']
    pins('U_RGB_POWER', '+5V', 'GND', 'RGB_ENABLE', 'RGB_CT', 'RGB_QOD', '+5V_RGB')
    pins('C_RGB_CT', 'RGB_CT', '+5V')
    assert parts['C_RGB_CT']['value'] == '10nF'
    pins('R_RGB_QOD', 'RGB_QOD', '+5V_RGB')
    pins('U_RGB', 'RGB_OUTPUT_ENABLE', 'RGB_DATA', 'GND', 'RGB_BUFFER', '+5V')
    pins('R_RGB', 'RGB_BUFFER', 'RGB_0')
    order = cfg['layout']['rgb_order']
    for index, key in enumerate(order):
        ref = f'LED{key}'
        assert parts[ref]['value'] == 'SK6812MINI-E-012'
        assert [parts[ref]['nets'][k] for k in ('1', '2', '3')] == ['GND', f'RGB_{index}', '+5V_RGB']
        if index+1 < len(order):
            assert parts[ref]['nets']['4'] == f'RGB_{index+1}'
        pins(f'C_LED{key}', '+5V_RGB', 'GND')
