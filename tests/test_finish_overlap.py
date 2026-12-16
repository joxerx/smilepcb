"""No KiCad required. Exercise the actual subprocess gate and snapshot identity."""
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from smilepcb.stm32 import overlap
from smilepcb.stm32.generate import run_stage


def prepared(tmp_path):
    project = tmp_path / 'routed/project'
    project.mkdir(parents=True)
    (project / 'board').write_bytes(b'original')
    route = project.parent
    (route / 'result.json').write_text(json.dumps({
        'generation_profile': overlap.STAGED_GENERATION_PROFILE, 'selected_path': 'ordered-native',
        'independent': {'pad_group_gaps': 0}}))
    return route


@pytest.mark.parametrize('bad_input', [b'', b'OK\n', b'accepted'])
def test_release_fails_closed(bad_input):
    with pytest.raises(SystemExit):
        overlap.require_release(BytesIO(bad_input))
    overlap.require_release(BytesIO(b'accepted\n'))


@pytest.mark.parametrize('edit', ['original', 'copy', 'gaps', 'fallback', 'profile'])
def test_invalidated_candidate(tmp_path, edit):
    route = prepared(tmp_path)
    overlap.snapshot(route / 'project', route)
    assert overlap.matches(route)
    proof = json.loads((route / 'result.json').read_text())
    if edit == 'original':
        (route / 'project/board').write_bytes(b'recovered')
    elif edit == 'copy':
        (route / 'early-input/project/board').write_bytes(b'changed')
    elif edit == 'gaps':
        proof['independent']['pad_group_gaps'] = 1
    elif edit == 'fallback':
        proof['selected_path'] = 'checked-generated-global-recovery'
    else:
        proof['generation_profile'] = 'native'
    (route / 'result.json').write_text(json.dumps(proof))
    assert not overlap.matches(route)


@pytest.mark.parametrize('decision', ['accepted', 'changed', 'cancel', 'failed', 'bad-hash', 'no-proof'])
def test_real_sibling(tmp_path, decision):
    route = prepared(tmp_path)
    script = tmp_path / 'worker.py'
    script.write_text('''
from pathlib import Path
import json,sys
assert sys.argv[2] == 'routed/early-input' and sys.argv[-1] == '--await-native'
out=Path(sys.argv[3])
(out/'project').mkdir(parents=True)
out.joinpath('waiting').touch()
if sys.stdin.buffer.readline()!=b'accepted\\n':
    raise SystemExit(4)
Path('firmware-built').touch()
if sys.argv[1]=='failed':
    raise SystemExit(5)
if sys.argv[1]=='bad-hash':
    out.joinpath('project/bad').touch()
result={'complete':True,'output_hashes':{}}
if sys.argv[1]!='no-proof': result['route_wait_s']=0.0
out.joinpath('result.json').write_text(json.dumps(result))
''')
    job = overlap.EarlyFinish(tmp_path, [sys.executable,str(script),decision,'routed','finished'],
                              os.environ.copy(),10)
    history = []
    started = time.monotonic()
    try:
        job.start_if_ready()
        assert job.child is None
        overlap.snapshot(route / 'project', route)
        job.start_if_ready()
        job.start_if_ready()
        while not (tmp_path / 'finished/waiting').exists():
            assert time.monotonic()-started < 4 and job.child.poll() is None
            time.sleep(.01)
        assert not (tmp_path/'firmware-built').exists()
        if decision=='accepted':
            assert job.finish(history,started)
            assert history[0]['overlap_s'] > 0
            assert (tmp_path/'firmware-built').exists()
        elif decision=='changed':
            (route/'project/board').write_bytes(b'new')
            assert not job.finish(history,started)
        elif decision in ('failed','bad-hash','no-proof'):
            with pytest.raises(subprocess.CalledProcessError if decision=='failed' else ValueError):
                job.finish(history,started)
            assert not history
    finally:
        job.close()
    assert job.child.poll() is not None
    if decision in ('changed','cancel'):
        assert not (tmp_path / 'finished').exists()
        assert not (tmp_path / 'firmware-built').exists()
        assert (tmp_path / 'discarded-cleanup').is_dir()


def test_timeout_still_bounds_polled_route(tmp_path):
    calls,history=[],[]
    with pytest.raises(subprocess.TimeoutExpired):
        run_stage('route',[sys.executable,'-c','import time; time.sleep(10)'],.35,
                  out=tmp_path,env=os.environ.copy(),history=history,
                  started=time.monotonic(),on_wait=lambda:calls.append(True))
    assert calls and history[0]['status']=='timeout'
