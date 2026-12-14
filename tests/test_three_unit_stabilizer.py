import pytest

from smilepcb import schematic
from smilepcb.keyboard_layout import PROFILE, parse_layout
from smilepcb.keyboard_libraries import create_libraries
from smilepcb.keyboard_model import design


def test_three_unit_key_has_its_own_underside_stabilizer():
    layout = parse_layout(
        '[["Esc", {"w": 3}, "Space"]]',
        dict(schema=1, name='3u control', profile=PROFILE,
             keycodes=['KC_ESC', 'KC_SPC'], rgb=False),
    )
    model = design(layout, controller_origin_mm=(0, 0))
    stabilizer = next(part for part in model['parts'] if part['ref'] == 'STAB2')
    assert stabilizer['footprint'] == 'KeyboardParts:STAB_3.00'
    assert stabilizer['pcb'] == layout['keys'][1]['center_mm']
    assert (stabilizer['side'], stabilizer['rotation']) == ('B.Cu', 180)


def test_materialized_three_unit_stabilizer_preserves_public_drills(tmp_path):
    stock = schematic.SUPPORT / 'footprints/Button_Switch_Keyboard.pretty'
    if not (stock / 'SW_Cherry_MX_2.00u_PCB.kicad_mod').is_file():
        pytest.skip('Requires the KiCad stock switch footprint library')
    create_libraries(tmp_path)
    footprint = schematic.read(tmp_path / 'KeyboardParts.pretty/STAB_3.00.kicad_mod')
    holes = [
        (*schematic.one(pad, 'at')[1:3], str(pad[2]), schematic.one(pad, 'drill')[1])
        for pad in schematic.children(footprint, 'pad')
    ]
    assert sorted(holes) == [
        (-19.05, -6.985, 'thru_hole', 3.048),
        (-19.05, 8.255, 'np_thru_hole', 3.9878),
        (19.05, -6.985, 'thru_hole', 3.048),
        (19.05, 8.255, 'np_thru_hole', 3.9878),
    ]
