"""Automatic engine selection at the installed CLI and build boundaries."""
import json
from pathlib import Path
import sys
import pytest

from smilepcb import cli
from smilepcb.stm32 import generate, spine_build

from smilepcb.stm32.generate import layout_inputs

FIXTURE = Path(__file__).resolve().parents[1]/'smilepcb/stm32/inputs/ansi61'


def test_auto_cli_needs_donor_and_leaves_existing_modes_explicit(monkeypatch, tmp_path):
    argv = ['smilepcb', 'build', '--kle', 'unused', '--tools', 'tools',
            '--output', str(tmp_path/'out'), '--auto-route']
    monkeypatch.setattr(sys, 'argv', argv)
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 2
    argv.append('--spine-first')
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    argv[-1:] = ['--controller-source', 'controller']
    monkeypatch.setattr(generate, '_execute', lambda *args: vars(args[-1]))
    received = []
    real = generate.generate_keyboard
    def capture(*args, **kwargs):
        received.append(real(*args, **kwargs))
        return {}
    monkeypatch.setattr(generate, 'generate_keyboard', capture)
    cli.main()
    assert received[-1]['auto_route'] and received[-1]['component_corridors']
    assert received[-1]['matrix_style'] == 'ordered'
    argv.remove('--auto-route')
    cli.main()
    assert not received[-1]['auto_route'] and not received[-1]['component_corridors']


@pytest.fixture
def auto(tmp_path, monkeypatch):
    layout, _ = generate.layout_inputs(FIXTURE/'layout.kle.json', FIXTURE/'keyboard.json',
                                       matrix_style='ordered')
    validate = generate.layout_inputs
    def inputs(*args, **kwargs):
        return layout, validate(*args, **kwargs)[1]
    monkeypatch.setattr(generate, 'layout_inputs', inputs)
    monkeypatch.setattr(generate, 'load_tools', lambda f: {})
    monkeypatch.setattr(generate, 'configure_kicad', lambda *a: None)
    monkeypatch.setattr(generate, 'validate_controller_source', lambda d: {})
    general_calls = []
    out = tmp_path/'new'
    def general(args, model, kle, config, directory, saved, *others):
        assert not (directory/'finished').exists() and not (directory/'checks').exists()
        assert (saved/'layout.kle.json').read_bytes() == kle.read_bytes()
        assert args.usb_max_length_nm == 15000000
        general_calls.append(model)
        return {'complete': True}
    monkeypatch.setattr(generate, '_pipeline', general)
    def run(**kwargs):
        return generate.generate_keyboard(FIXTURE/'layout.kle.json', FIXTURE/'keyboard.json',
                     tmp_path/'tools', out, auto_route=True, controller_source=tmp_path/'source',
                     usb_max_length_nm=15000000, **kwargs)
    return layout, general_calls, run, out


def test_fast_success_does_not_run_general(auto, monkeypatch):
    _, calls, run, out = auto
    monkeypatch.setattr(spine_build, 'build', lambda *a: {'complete': True})
    result = run()
    assert result['route_selection']['engine'] == 'spine-first' and not calls
    assert json.loads((out/'result.json').read_text()) == result


@pytest.mark.parametrize('case', ['rotated','no-rgb','legacy','no-inset-seat'])
def test_incompatible_inputs_go_directly_to_general(auto, case, monkeypatch):
    layout, calls, run, out = auto
    if case == 'rotated':
        layout['keys'][0]['angle_deg'] = -7
    if case == 'no-rgb':
        layout['rgb'] = False
    if case == 'no-inset-seat':
        grid = FIXTURE.parent/'st40-grid48'
        layout.update(layout_inputs(grid/'layout.kle.json',grid/'keyboard.json',
                                            matrix_style='ordered')[0])
        layout['rgb'] = True
        layout['keys'][0]['center_mm'][0] += .25
    monkeypatch.setattr(spine_build, 'worker', lambda *a, **kw: pytest.fail('unexpected routing'))
    result = run(**({'routing_quality':'legacy'} if case=='legacy' else {}))
    assert calls == [layout] and not (out/'rejected-spine').exists()
    assert result['route_selection']['engine'] == 'general'


@pytest.mark.parametrize('case', ['drc','gap','native','erc','parity','tool','qmk'])
def test_retry_isolated_and_limited_to_route_failures(auto, monkeypatch, case):
    model, calls, run, out = auto
    attempts = []
    for name in ('create_libraries','write_schematic','write_qmk','record_creation'):
        monkeypatch.setattr(spine_build, name, lambda *a, **kw: None)
    monkeypatch.setattr(spine_build, 'export_netlist', lambda *a: ({},{},{}))
    def worker(script, req, log, **kwargs):
        spec = req['cfg']['spine_plan']
        attempts.append((spec.get('bottom_smt', False), spec['banks']))
        log.write_text('diagnostic')
        if case == 'tool':
            raise RuntimeError('worker failed')
        if case == 'native':
            return {'unavailable': 'lane blocked'}
        return {'pad_gaps': {'test':1} if case == 'gap' else {}}
    def checks(project, folder, *args, **kwargs):
        folder.mkdir()
        rules = {key:dict(exit_code=0, severity={}, types={}, unconnected_items=0,
                          schematic_parity=0) for key in ('erc', 'drc')}
        if case in rules:
            rules[case].update(exit_code=5, severity={'error':1})
        if case == 'parity':
            rules['drc']['schematic_parity'] = 1
        return rules
    def firmware(*args):
        assert case == 'qmk'
        raise ValueError('firmware failed')
    monkeypatch.setattr(spine_build,'worker',worker)
    monkeypatch.setattr(spine_build,'rule_checks',checks)
    monkeypatch.setattr(spine_build,'compile_qmk',firmware)
    if case in ('erc','parity','tool','qmk'):
        with pytest.raises((RuntimeError, ValueError), match='failed|not clean'):
            run()
        assert not calls and not (out/'result.json').exists()
        assert len(attempts) == 1 and attempts[0][0]
        return
    selected = run()['route_selection']
    assert calls == [model] and selected['engine'] == 'general'
    assert attempts == [(True, attempts[0][1]), (False, attempts[0][1])]
    assert (out/'rejected-bottom'/'routing.log').read_text() == 'diagnostic'
    assert (out/selected['rejected_attempt']/'routing.log').read_text() == 'diagnostic'
    assert (out/'selection.json').is_file()


@pytest.mark.parametrize('requested,expected', [({}, 'legacy'), ({'routing_quality': 'turns'}, 'turns')])
def test_rotated_costs_respect_explicit_profile(auto, requested, expected):
    model, calls, run, _ = auto
    model['keys'][0]['angle_deg'] = 13
    selected = run(**requested)['route_selection']
    assert calls == [model] and selected['routing_quality'] == expected


def test_auto_no_bay_uses_inset_before_general(auto, monkeypatch):
    model, calls, run, out = auto
    grid = FIXTURE.parent/'st40-grid48'
    model.update(layout_inputs(grid/'layout.kle.json', grid/'keyboard.json', matrix_style='ordered')[0])
    model['rgb'] = True
    seen = []
    def unavailable(program):
        seen.append(program)
        return None
    monkeypatch.setattr(spine_build.shutil, 'which', unavailable)
    choice = run()['route_selection']
    assert seen == ['c++'] and calls == [model]
    assert 'C++17' in choice['reason'] and not (out/'finished').exists()


def test_explicit_frame_never_falls_back_to_other_outline(auto, tmp_path):
    model, calls, run, _ = auto
    model['keys'][0]['angle_deg'] = 7
    with pytest.raises(ValueError, match='mechanical frame'):
        run(inset_frame=tmp_path/'frame.json')
    assert not calls
