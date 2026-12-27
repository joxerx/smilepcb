from collections import Counter
import json
import pytest
from smilepcb.promicro.profile import design, land, PINS, matrix

GEOMETRY = '[[{"r":5},"0,0",{"x":3},"1,0"],["0,1",{"x":3},"1,1"],["0,2",{"x":3},"1,2"]]'


def test_castellated_top_view():
    assert land(1) == pytest.approx((-9.36,3.81))
    assert land(12) == pytest.approx((-9.36,31.75))
    assert land(24) == pytest.approx((9.36,3.81))
    assert land(13) == pytest.approx((9.36,31.75))
    assert PINS[:4] == ('GP0','GP1','GND','GND')
    assert PINS[-4:] == ('3V3','RUN','GND','RAW')
    assert len({p for p in PINS if p.startswith('GP')}) == 18


def test_full_capacity_no_shared_gpio():
    cfg = dict(module_center_x=0,keys=[dict(label=f'{r},{c}',center_mm=[r-7,c])
                for r in range(12) for c in range(8)])
    matrix(cfg)
    gpio = cfg['gpio']
    signals = gpio['rows'] + gpio['address'] + [gpio[k] for k in gpio if k.startswith('rgb_')]
    assert Counter(signals)==Counter(p for p in PINS if p.startswith('GP'))


@pytest.mark.parametrize('bad', ['0,0','1,8','12,0'])
def test_invalid_coordinates(bad):
    with pytest.raises(ValueError):
        design(GEOMETRY.replace('1,2',bad))


def test_no_free_edge_rejected():
    with pytest.raises(ValueError,match='unobstructed'):
        design(json.dumps([['A','B','C']]*4))


def test_safe_qmk_identifiers():
    with pytest.raises(ValueError,match='KC_'):
        design(GEOMETRY,['KC_A;bad']*6)


def banks(rows,left,right):
    return json.dumps([['A']*left + [{'x':3}] + ['B']*right for _ in range(rows)])


@pytest.mark.parametrize('r,l,h', [(3,2,3),(4,5,5),(5,6,6),(8,4,5)])
def test_module_spines_map_physical_ranks(r,l,h,tmp_path):
    from smilepcb.promicro.firmware import write
    cfg = design(banks(r,l,h))
    spec = cfg['spine_plan']
    assert spec['split']==l and len(spec['rows'])==r
    gpio = cfg['layout']['gpio']
    signals = gpio['cols'] + gpio['address'] + [gpio[k] for k in gpio if k.startswith('rgb_')]
    assert len(set(signals))==len(signals)==l+h+6
    parts = {p['ref']:p for p in cfg['parts']}
    assert cfg['qmk']['diode_direction']=='COL2ROW'
    for i, pin in enumerate([15,14,13,12,11,10,9,7]):
        assert parts['U_SCAN']['nets'][str(pin)]==('ROW' if i<r else 'NC_Y')+str(i)
    for i, line in enumerate(spec['rows']):
        for c, k in enumerate(line):
            assert parts[f'D{k}']['nets']['1']==f'ROW{i}'
            assert parts[f'SW{k}']['nets']['1']==f'COL{c}'
            assert parts['U_MCU']['nets'][str(PINS.index(gpio['cols'][c])+1)]==f'COL{c}'
    for i,k in enumerate(cfg['layout']['rgb_order']):
        assert parts[f'LED{k}']['nets']['2']==f'RGB_{i}'
    write(tmp_path,cfg)
    source = (tmp_path/'qmk/matrix.c').read_text()
    assert 'sense[MATRIX_COLS]' in source and 'sample[c] |= (matrix_row_t)1 << r' in source
    assert '@' not in source


def test_spine_request_does_not_fall_back():
    from smilepcb.keyboard_routing.spine_plan import SpineUnavailable
    with pytest.raises(SpineUnavailable):
        design(banks(4,7,5))
    with pytest.raises(SpineUnavailable):
        design(banks(4,4,4).replace('{"x": 3}','{"x": 4}',1))


@pytest.mark.parametrize('angle', [5,11])
def test_tilted_wings_keep_matrix_and_aim_leds(angle,tmp_path):
    from smilepcb.promicro.firmware import write
    from smilepcb.key_pose import local
    kle = [[{'r':angle,'rx':0,'ry':0},'0,0','0,1'],['1,0','1,1'],['2,0','2,1'],
           [{'r':-angle,'rx':6,'ry':0},'3,1','3,0'],['4,1','4,0'],['5,1','5,0']]
    cfg=design(json.dumps(kle))
    spec=cfg['spine_plan']
    assert spec['wings'] and len(spec['rows'])==len(spec['signs'])==6
    layout=cfg['layout']
    assert sorted(layout['rgb_order'])==list(range(1,13))
    items={p['ref']:p for p in cfg['parts']}
    for k in layout['keys']:
        i=str(k['id'])
        r,c=k['matrix']
        assert k['label']==f'{r},{c}'
        assert items['SW'+i]['nets']=={'1':f'COL{c}','2':'KEY'+i}
        assert items['D'+i]['nets']=={'1':'KEY'+i,'2':f'ROW{r}'}
        led=items['LED'+i]
        assert led['pcb']==list(local(k,0,5.18))
        assert led['nets']['2']=='RGB_'+str(layout['rgb_order'].index(k['id']))
    assert items['U_SCAN']['nets']['15']=='COL0'
    assert cfg['qmk']['diode_direction']=='ROW2COL'
    write(tmp_path,cfg)
    assert 'sense[MATRIX_ROWS]' in (tmp_path/'qmk/matrix.c').read_text()


def test_direct_wing_scan_needs_no_external_logic(tmp_path):
    from smilepcb.promicro.firmware import write
    kle=[]
    for side,angle in enumerate((6,-6)):
        for r in range(5):
            row=[{'r':angle,'rx':side*13,'ry':0}] if not r else []
            kle.append(row+[f'{side*5+r},{c}' for c in range(8)])
    cfg=design(json.dumps(kle),rgb=False)
    items={p['ref']:p for p in cfg['parts']}
    assert set(items)=={'U_MCU'}|{f'{ref}{i}' for ref in ('SW','D') for i in range(1,81)}
    assert cfg['layout']['rgb_order']==[]
    assert set(cfg['qmk']['matrix_pins'])=={'rows','cols'}
    assert 'rgb_matrix' not in cfg['qmk']
    used=[]
    for group,pins in cfg['qmk']['matrix_pins'].items():
        for i,pin in enumerate(pins):
            assert items['U_MCU']['nets'][str(PINS.index(pin)+1)]==group[:-1].upper()+str(i)
            used.append(pin)
    assert len(used)==len(set(used))==18
    write(tmp_path,cfg)
    assert not (tmp_path/'qmk/matrix.c').exists()
    assert not (tmp_path/'qmk/rgb_power.c').exists()
    kle.append(['10,0'])
    with pytest.raises(ValueError,match='Not enough castellated'):
        design(json.dumps(kle),rgb=False)


def test_public_command_disallows_silent_empty_keymap(tmp_path):
    from smilepcb.promicro.__main__ import prepare
    path = tmp_path/'layout.json'
    path.write_text(GEOMETRY)
    with pytest.raises(ValueError,match='--keycodes'):
        prepare(path,tmp_path)
    assert not (tmp_path/'project').exists()


def test_public_command_requires_new_target(tmp_path,monkeypatch):
    from smilepcb.promicro.__main__ import build
    from types import SimpleNamespace
    monkeypatch.setattr('smilepcb.keyboard_tools.load_tools',lambda path:{})
    with pytest.raises(FileExistsError):
        build(SimpleNamespace(tools=None,keycodes=None,output=tmp_path))
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("columns,rows,angle", [(6,3,8),(4,4,11),(5,4,5)])
def test_wing_matrix_without_coordinate_labels_keeps_each_half_row(columns,rows,angle):
    pitch=columns*2+3
    left=[[{"r":angle,"rx":0,"ry":0}]+["A"]*columns]+[["A"]*columns]*(rows-1)
    right=[[{"r":-angle,"rx":pitch,"ry":0,"x":-columns}]+["B"]*columns]+[
        [{"x":-columns}]+["B"]*columns]*(rows-1)
    for rgb in (True,False):
        cfg=design(json.dumps(left+right),rgb=rgb)
        layout=cfg["layout"]
        assert (layout["rows"],layout["cols"])==(rows*2,columns)
        for i,key in enumerate(layout["keys"]):
            row,col=divmod(i,columns)
            assert key["matrix"]==[row,columns-1-col if row<rows else col]


def test_back_decoder_moves_with_its_bypass_and_keeps_the_scan_and_module():
    both = design(GEOMETRY, rgb=True, bottom_smt=False)
    back = design(GEOMETRY, rgb=True)
    assert back['layout'] == both['layout']
    assert back['spine_plan'] == both['spine_plan']
    assert back['qmk'] == both['qmk']
    parts = {q['ref']: q for q in back['parts']}
    for old in both['parts']:
        new = parts[old['ref']]
        if old['ref'] in ('C_SCAN', 'U_SCAN'):
            assert new['side'] == 'B.Cu' and old['side'] == 'F.Cu'
            assert new['rotation'] == 180
            assert new['pcb'][0] == old['pcb'][0]
            assert old['pcb'][1]+new['pcb'][1] == 2*parts['U_SCAN']['pcb'][1]
            assert new['nets'] == old['nets']
        else:
            assert new == old
    assert parts['U_MCU']['side'] == 'F.Cu'
    assert design(GEOMETRY, rgb=False) == design(GEOMETRY, rgb=False, bottom_smt=False)


def test_back_decoder_retries_only_a_geometry_rejection(tmp_path):
    from smilepcb.keyboard_routing.spine_plan import SpineUnavailable
    from smilepcb.promicro.__main__ import _select_population
    calls = []
    def attempt(bottom):
        calls.append(bottom)
        if bottom:
            (tmp_path/'project').mkdir()
            (tmp_path/'selection.json').write_text('rejected')
            raise SpineUnavailable('blocked')
        assert not (tmp_path/'project').exists()
        assert (tmp_path/'rejected-bottom'/'selection.json').read_text() == 'rejected'
        return 'ok'
    value, result = _select_population(tmp_path, True, attempt)
    assert value == 'ok' and calls == [True, False]
    assert result == {'mode': 'dual', 'reason': 'blocked'}
    def crash(bottom):
        assert bottom
        raise RuntimeError('native failure')
    with pytest.raises(RuntimeError, match='native failure'):
        _select_population(tmp_path, True, crash)


def test_decoder_retry_requires_a_clean_schematic_and_working_tools():
    from smilepcb.promicro.__main__ import _can_retry
    report = dict(erc={'exit_code': 0}, drc=dict(exit_code=5, schematic_parity=0,
                  unconnected_items=1, severity={}), routing=dict(layers=2, fallback=False, pad_gaps={}))
    assert _can_retry(report)
    for field in (dict(exit_code=1), dict(schematic_parity=1)):
        assert not _can_retry({**report, 'drc': {**report['drc'], **field}})
    assert not _can_retry({**report, 'erc': {'exit_code': 5}})
