"""Offline tests for the one-command download. No macOS tools required."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest
from smilepcb.keyboard_tools import load_tools

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'installer'))
try:
    import download
    import install as kit
finally:
    sys.path.pop(0)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def test_lock_and_target_selection():
    lock = json.loads((ROOT/'installer/macos-arm64.json').read_text())
    assert kit.STM_ONLY <= lock.keys()
    assert set(kit.SUBMODULES) | {'make', 'python', 'gcc', 'qmk', 'kicad'} <= lock.keys() - kit.STM_ONLY
    assert len({entry['sha256'] for entry in lock.values()}) == len(lock)
    for name, entry in lock.items():
        assert Path(name).name == name
        assert entry['url'].startswith('https://')
        assert len(bytes.fromhex(entry['sha256'])) == 32
        assert entry['size'] > 0


@pytest.mark.parametrize('controller,case,physical,valid', [
    ('stm32', True, False, True), ('promicro', False, True, True),
    ('promicro', True, False, False), ('stm32', False, True, False),
    ('other', False, False, False), ('stm32', 'false', False, False),
])
def test_profile_options(tmp_path,controller,case,physical,valid):
    path=tmp_path/'project.smilepcb.json'
    path.write_text(json.dumps(dict(format='smilepcb-project',version=1,name='x',assignments=['KC_A'],
                                    source='[]',rgb=True,case=case,physicalRows=physical,controller=controller)))
    if valid:
        assert kit.inputs(tmp_path)==(path.read_bytes(), controller, case, physical)
    else:
        with pytest.raises(ValueError):
            kit.inputs(tmp_path)


def test_download_resumes_rejects_corruption_and_uses_valid_cache(tmp_path,monkeypatch):
    data=b'known bytes'
    spec=dict(url='https://example.org/source',sha256=digest(data),size=len(data))
    received=[]
    def fake_curl(args,**kwargs):
        received.append(args)
        path=Path(args[args.index('--output')+1])
        path.write_bytes(b'other bytes' if len(received)==1 else data)
        return subprocess.CompletedProcess(args,0)
    monkeypatch.setattr(subprocess,'run',fake_curl)
    with pytest.raises(ValueError,match='verification'):
        download.fetch(tmp_path,'gcc',spec)
    assert not list(tmp_path.iterdir())
    partial=tmp_path/(digest(data)+'.part')
    partial.write_bytes(data[:3])
    valid=download.fetch(tmp_path,'gcc',spec)
    assert '--continue-at' in received[1]
    assert download.fetch(tmp_path,'gcc',spec)==valid and len(received)==2
    valid.write_bytes(b'other bytes')
    assert download.fetch(tmp_path,'gcc',spec).read_bytes()==data and len(received)==3
    with pytest.raises(ValueError):
        download.fetch(tmp_path,'gcc',dict(spec,url='http://example.org/source'))


def test_module_avoids_stm32_dependencies(tmp_path):
    app=tmp_path/'KiCad.app'
    for name in ['MacOS/kicad-cli','Frameworks/Python.framework/Versions/Current/bin/python3']:
        path=app/'Contents'/name
        path.parent.mkdir(parents=True)
        path.touch()
    (app/'Contents/SharedSupport').mkdir()
    (tmp_path/'Makefile').touch()
    tools=dict(kicad_app=str(app),qmk_home=str(tmp_path),qmk_bin=sys.executable,
               arm_gcc=sys.executable,compiler_libraries=[])
    file=tmp_path/'tools.json'
    file.write_text(json.dumps(tools))
    assert 'java' not in load_tools(file,module=True)
    with pytest.raises(ValueError,match='java'):
        load_tools(file)


def test_order_rejects_changed_files_in_archive(tmp_path):
    folder=tmp_path/'Order'
    folder.mkdir()
    files={'Guide.html':b'guide','manifest.json':b'{"checks":{"erc":0,"drc":0,"opens":0,"parity":0}}'}
    files['SHA256SUMS']=''.join(f'{digest(value)}  {key}\n' for key,value in files.items()).encode()
    for name,data in files.items():
        (folder/name).write_bytes(data)
    for corrupt in (False,True):
        with ZipFile(tmp_path/'Order.zip','w') as z:
            for name,data in files.items():
                z.writestr(name,b'modified' if corrupt and name=='Guide.html' else data)
        if corrupt:
            with pytest.raises(ValueError,match='digest'):
                kit.check_order(tmp_path)
        else:
            assert kit.check_order(tmp_path)['checks']['opens']==0


def test_installed_cache_binds_files_links_modes_and_options(tmp_path):
    import tool_cache as cache
    specs = {'gcc': {'sha256': 'a'*64}}
    key = cache.identity('common',specs,'wheel1')
    assert key != cache.identity('common',specs,'wheel2')
    assert key != cache.identity('common',{'gcc':{'sha256':'b'*64}},'wheel1')
    assert key != cache.identity('stm32',specs,'wheel1')
    def prepare(folder):
        (folder/'bin').mkdir()
        (folder/'bin/gcc').write_bytes(b'binary')
        (folder/'alias').symlink_to('bin/gcc')
    assert cache.lookup(tmp_path,key) is None
    folder = cache.install(tmp_path,key,prepare)
    assert cache.lookup(tmp_path,key)==folder
    (folder/'bin/gcc').write_bytes(b'broken')
    assert cache.lookup(tmp_path,key) is None
    folder = cache.install(tmp_path,key,prepare)
    (folder/'bin/gcc').chmod(0o755)
    assert cache.lookup(tmp_path,key) is None
    folder = cache.install(tmp_path,key,prepare)
    (folder/'alias').unlink()
    (folder/'alias').symlink_to('/tmp')
    assert cache.lookup(tmp_path,key) is None
    folder = cache.install(tmp_path,key,prepare)
    (folder/'extra').touch()
    assert cache.lookup(tmp_path,key) is None


def test_incomplete_installation_cannot_be_reused(tmp_path):
    import tool_cache as cache
    key = 'b'*64
    def fail(folder):
        (folder/'bin').touch()
        raise OSError('interrupted')
    with pytest.raises(OSError,match='interrupted'):
        cache.install(tmp_path,key,fail)
    assert cache.lookup(tmp_path,key) is None
    assert not list(tmp_path.iterdir())
    folder = cache.install(tmp_path,key,lambda path:(path/'bin').touch())
    (tmp_path/(key[:24]+'.json')).write_text('truncated')
    assert cache.lookup(tmp_path,key) is None
    assert folder.exists()
