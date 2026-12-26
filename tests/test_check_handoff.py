"""Native report reuse is scoped to one process and one exact saved project."""
from pathlib import Path
import shutil
import pytest

from smilepcb import manufacturing as factory
from smilepcb.check_handoff import CheckHandoff, fingerprint, FLAGS, BOARD_FLAGS

CLEAN_ERC = b'{"sheets":[{"violations":[]}]}'
CLEAN_DRC = b'{"violations":[],"unconnected_items":[],"schematic_parity":[]}'


def setup_project(tmp_path):
    project = tmp_path/'input'
    project.mkdir()
    for name in ['keyboard.kicad_sch','keyboard.kicad_pcb','keyboard.kicad_pro',
                 'matrix.kicad_sch','KeyboardParts.kicad_sym','sym-lib-table','fp-lib-table',
                 'KeyboardParts.pretty/MX.kicad_mod']:
        dest=project/name
        dest.parent.mkdir(exist_ok=True)
        dest.write_text(name)
    cli=tmp_path/'kicad-cli'
    cli.write_text('test binary')
    config=tmp_path/'config/10.0'
    config.mkdir(parents=True)
    (config/'fp-lib-table').write_text(str(project.resolve())+'/KeyboardParts.pretty')
    (config/'sym-lib-table').write_text('library table')
    return project, cli, {'KICAD_CONFIG_HOME':str(config.parent)}


@pytest.mark.parametrize('name', ['keyboard.kicad_pcb','keyboard.kicad_sch','keyboard.kicad_pro',
                                  'keyboard.kicad_dru','matrix.kicad_sch','KeyboardParts.kicad_sym',
                                  'KeyboardParts.pretty/MX.kicad_mod','sym-lib-table','fp-lib-table'])
def test_changed_input_never_matches(tmp_path,name):
    root,cli,env=setup_project(tmp_path)
    key=fingerprint(root,cli,env)
    handoff=CheckHandoff()
    handoff.capture(key,key,[CLEAN_ERC,CLEAN_DRC])
    assert handoff.matching(key)
    (root/name).write_text('altered')
    assert not handoff.matching(fingerprint(root,cli,env))


def test_invalidated_by_cli_library_or_unstable_source(tmp_path):
    root,cli,env=setup_project(tmp_path)
    key=fingerprint(root,cli,env)
    cli.write_text('new CLI')
    changed=fingerprint(root,cli,env)
    assert changed != key
    assert fingerprint(root,cli,dict(env,KICAD10_SYMBOL_DIR='other')) != changed
    handoff=CheckHandoff()
    handoff.capture(key,changed,[CLEAN_ERC,CLEAN_DRC])
    assert handoff.matching(changed) is None
    handoff.capture(key,key,[CLEAN_ERC,CLEAN_DRC.replace(b'"violations":[]',b'"violations":[{}]')])
    assert handoff.matching(key) is None


class StopAfterValidation(Exception):
    pass


@pytest.mark.parametrize('changed,violation',[(False,False),(True,False),(False,True)])
def test_export_always_refills_and_fails_on_new_opens(tmp_path,monkeypatch,changed,violation):
    root,cli,env=setup_project(tmp_path)
    key=fingerprint(root,cli,env)
    handoff=CheckHandoff()
    handoff.capture(key,key,[CLEAN_ERC,CLEAN_DRC])
    stage=tmp_path/'order'
    dest=stage/'KiCad'
    shutil.copytree(root,dest)
    (Path(env['KICAD_CONFIG_HOME'])/'10.0/fp-lib-table').write_text(str(dest.resolve())+'/KeyboardParts.pretty')
    assert fingerprint(dest,cli,env)==key
    if changed:
        (dest/'matrix.kicad_sch').write_text('changed')
    monkeypatch.setattr(factory,'kicad_environment',lambda *a:env)
    calls=[]
    def execute(env,cli,project,*args):
        if args[0]=='version':
            return '10.0.7'
        if args[1]=='export':
            raise StopAfterValidation
        assert set(FLAGS).issubset(args)
        if args[1]=='drc':
            assert set(BOARD_FLAGS).issubset(args)
        target=project/args[args.index('-o')+1]
        calls.append((target.name,'--refill-zones' in args))
        report=CLEAN_ERC if args[1]=='erc' else CLEAN_DRC
        if violation and '--refill-zones' in args:
            report=report.replace(b'"unconnected_items":[]',b'"unconnected_items":[{}]')
        target.write_bytes(report)
    monkeypatch.setattr(factory,'run_tool',execute)
    with pytest.raises(ValueError if violation else StopAfterValidation):
        factory.export(str(cli),stage,tmp_path,[],{},handoff=handoff)
    normal=[('ERC.json',False),('DRC.json',False)] if changed else []
    assert calls==normal+[('DRC-refill.json',True)]
