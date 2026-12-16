import json
from pathlib import Path
import sys
import pytest


@pytest.mark.parametrize('authorize, batch', [(True, True), (False, True), (False, False)])
def test_connected_board_still_waits_for_route(tmp_path, monkeypatch, authorize, batch):
    """Drive the real complete.py past the zero-gaps loop and its firmware gate."""
    import os
    import runpy
    import threading
    from types import SimpleNamespace
    from smilepcb import keyboard_tools, keyboard_firmware, keyboard_layout
    from smilepcb import keyboard_recovery, schematic, usb_policy, lab_tools
    from smilepcb.keyboard_routing import generated_provenance
    from smilepcb.stm32 import context, fast_finish

    monkeypatch.setattr(lab_tools, 'rule_checks', lambda *a, **k: pytest.fail('Unapproved checks'))
    events = []
    seed = tmp_path / 'routed/early-input'
    project = seed / 'project'
    project.mkdir(parents=True)
    (seed/'result.json').write_text(json.dumps({'generation_profile':'dsn-process-v2'}))
    (project/'layout.kle.json').write_text('[]')
    (project/'keyboard.json').write_text('{}')
    (project/'.smilepcb-keyboard.json').write_text('{"layout":{"keys":[]},"plane_nets":[]}')
    monkeypatch.setenv(context.WORKSPACE, str(tmp_path))
    monkeypatch.setenv(context.INPUTS, str(project))
    monkeypatch.setattr(context, 'install_cancellation_handler', lambda: None)
    monkeypatch.setattr(keyboard_tools, 'load_tools', lambda _: {})
    monkeypatch.setattr(keyboard_tools, 'configure_kicad', lambda *_: None)
    monkeypatch.setattr(keyboard_layout, 'parse_layout', lambda *_: {'keys':[]})
    monkeypatch.setattr(keyboard_recovery, 'controller_interface_ids', lambda _: [])
    monkeypatch.setattr(keyboard_recovery, 'recover_generated', lambda a,b,proof,*_,**kw:proof)
    monkeypatch.setattr(keyboard_firmware, 'write_qmk', lambda *_: None)
    monkeypatch.setattr(keyboard_firmware, 'compile_qmk', lambda *_: events.append('qmk') or {})
    monkeypatch.setattr(usb_policy, 'configured_usb_max_length_nm', lambda _: None)
    monkeypatch.setattr(schematic, 'read', lambda _: [['segment',['net','USB_DP'],['uuid','example']]])
    monkeypatch.setattr(generated_provenance, 'generated_ids', lambda *_: [])
    proof = dict(pad_group_gaps=0, pad_groups_missing={}, disconnected_pad_groups={})
    monkeypatch.setattr(generated_provenance,'tracked_worker',lambda *a,**kw: proof.copy())

    def attempt(*args, verify, **kw):
        if not batch:
            return dict(accepted=False)
        return dict(accepted=True, independent=verify(project/'board'), checks={},
                    stages={'corners':{}})
    monkeypatch.setattr(fast_finish, 'attempt', attempt)
    script = Path(context.__file__).with_name('complete.py')
    monkeypatch.setattr(sys, 'argv', [str(script), 'tools', 'routed/early-input', 'finished',
                        'keyboard', '--generation-profile','dsn-process-v2','--fast-finish','--await-native'])
    monkeypatch.setattr(sys, 'path', sys.path.copy())
    received, release = threading.Event(), threading.Event()

    def respond():
        with os.fdopen(w,'wb') as stream:
            if received.wait(2):
                events.append('released' if authorize else 'cancelled')
                if authorize:
                    stream.write(b'accepted\n')
            release.set()

    r,w = os.pipe()
    with os.fdopen(r,'rb') as pipe:
        def read():
            received.set()
            return pipe.readline()
        monkeypatch.setattr(sys, 'stdin', SimpleNamespace(buffer=SimpleNamespace(readline=read)))
        thread = threading.Thread(target=respond)
        thread.start()
        try:
            if authorize:
                runpy.run_path(str(script))
                assert events == ['released','qmk']
                result=json.loads((tmp_path/'finished/result.json').read_text())
                assert result['route_wait_s'] >= 0
            else:
                with pytest.raises(SystemExit, match='Discarded'):
                    runpy.run_path(str(script))
                assert events == ['cancelled']
                assert not (tmp_path/'finished/result.json').exists()
        finally:
            received.set()
            thread.join(3)
            assert release.is_set()
