"""Build a castellated SparkFun Pro Micro RP2040 keyboard on two layers."""
import argparse
import csv
import json
import os
from pathlib import Path
from ..build_progress import phase, reporting
import subprocess
import time


def dump(path,data):
    path.write_text(json.dumps(data,indent=2)+'\n')


def prepare(kle,out,codes=None,*,rgb=True,physical_rows=False,source=None,name=None):
    from .. import lab_tools
    from ..keyboard_build import write_schematic
    from ..keyboard_libraries import create_libraries
    from ..keyboard_process import project_settings, COMPACT_VIAS
    from . import profile,firmware
    text = source if source is not None else kle.read_bytes().decode('utf-8')
    cfg = profile.design(text,codes,rgb=rgb,physical_rows=physical_rows)
    if name is not None:
        cfg['layout']['name']=name
    if all(k['keycode']=='KC_NO' for k in cfg['layout']['keys']):
        raise ValueError('All keys are disabled. Supply --keycodes with a JSON array in KLE order.')
    project = out/'project'
    project.mkdir(parents=True)
    (project/'layout.kle.json').write_text(text)
    dump(project/'keyboard.json',dict(schema=1,name=cfg['layout']['name'],profile=profile.PROFILE,
        keycodes=[k['keycode'] for k in cfg['layout']['keys']],rgb=rgb,
        routing_engine='spine-first'))
    if physical_rows:
        dump(project/'matrix-map.json', [
            dict(id=k['id'], label=k['label'], matrix=k['matrix'], keycode=k['keycode'])
            for k in cfg['layout']['keys']])
    symbols = create_libraries(project)
    profile.library(project,symbols)
    write_schematic(project,cfg,symbols)
    dump(project/'keyboard.kicad_pro',project_settings(COMPACT_VIAS))
    firmware.write(project,cfg)
    with (project/'BOM.csv').open('w',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(['Reference','Value','Footprint','Side'])
        for component in cfg['parts']:
            if not component['ref'].startswith('#'):
                writer.writerow([component[i] for i in ('ref','value','footprint','side')])
    pins,paths,fields = lab_tools.export_netlist(project,out/'netlist.xml','keyboard')
    for item in cfg['parts']:
        ref = item['ref']
        if ref.startswith('#'):
            continue
        nets = {number:net for (name,number),net in pins.items() if name==ref}
        for pin,expected in item['nets'].items():
            if pin not in item.get('no_connect',[]) and nets.get(pin)!=expected:
                raise ValueError(f'Netlist mismatch at {ref}.{pin} {expected} {nets.get(pin)}')
        item['nets'] = nets
    dump(project/'.smilepcb-keyboard.json',cfg)
    request = dict(operation='create',board=str(project/'keyboard.kicad_pcb'),paths=paths,fields=fields)
    dump(out/'create.json',request)
    return project


def arguments(parser):
    inputs=parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument('--kle',type=Path)
    inputs.add_argument('--project',type=Path,help='Builder v1 project with keycodes and RGB setting')
    parser.add_argument('--package',type=Path,help='Export manufacturing files to a new sibling directory and ZIP')
    for name in ('tools','output'):
        parser.add_argument('--'+name,required=True,type=Path)
    parser.add_argument('--keycodes',type=Path,help='JSON array of KC_ codes in KLE order')
    parser.add_argument('--physical-rows',action='store_true',
                        help='Reassign displaced outer keys to their physical rows on tilted banks. Changes scan coordinates.')
    parser.add_argument('--rgb',action='store_true',help='Use a 74HC138 decoder and switched per-key RGB')


def build(args):
    from ..keyboard_tools import load_tools, configure_kicad
    start=time.monotonic()
    out=args.output.resolve()
    if out.exists():
        raise FileExistsError(f'Choose a new output path. {out} already exists.')
    source=name=codes=None
    rgb=args.rgb
    if args.project:
        if args.keycodes or args.rgb:
            raise ValueError('Project already contains RGB and keycodes. Omit --rgb and --keycodes.')
        from ..builder_project import read_project
        source,name,rgb,codes=read_project(args.project,'promicro')
    if args.package:
        from ..manufacturing import check_destination,package
        check_destination(args.output,args.package)
    tools=load_tools(args.tools,module=True)
    if args.keycodes:
        codes=json.loads(args.keycodes.read_text())
        if not isinstance(codes,list):
            raise ValueError('Provide a JSON array with one KC_ code per key')
    out.mkdir(parents=True,exist_ok=False)
    configure_kicad(tools,out)
    from .. import lab_tools
    from ..keyboard_firmware import compile_qmk
    phase('layout')
    project=prepare(args.kle,out,codes,rgb=rgb,physical_rows=args.physical_rows,source=source,name=name)
    placed=time.monotonic()
    phase('route', 'Placed components. Routing with the two-layer spine engine.')
    env=lab_tools.environment()
    # Keep host binary extensions out of the KiCad interpreter.
    native=out/'native-python'/'smilepcb'
    env['PYTHONPATH']=str(out/'native-python')
    command=[lab_tools.KICAD_PYTHON,'-m','smilepcb.promicro.spine_native',str(project)]
    native.symlink_to(Path(__file__).resolve().parents[1],target_is_directory=True)
    try:
        subprocess.run(command,env=env,check=True,timeout=210,cwd=out)
    finally:
        native.unlink()
    routed=time.monotonic()
    from ..check_handoff import CheckHandoff
    # An order must pass both the as-saved and the freshly refilled DRC.
    # Standalone carrier builds keep their original refill check.
    handoff=CheckHandoff() if args.package else None
    phase('checks', 'Checking saved KiCad files.')
    result=lab_tools.rule_checks(project,out/'checks','keyboard',timeout_s=210,
                                refill=not args.package,handoff=handoff)
    checked=time.monotonic()
    routing=json.loads((out/'selection.json').read_text())
    result['routing']=routing
    if (routing['pad_gaps'] or routing['layers']!=2 or routing['fallback']
            or any(result[k]['exit_code'] or result[k]['severity'] or result[k]['unconnected_items']
                   or result[k]['schematic_parity'] for k in ('erc','drc'))):
        dump(out/'result.json',result)
        raise ValueError('Board checks failed. Inspect result.json and checks/ before continuing.')
    phase('qmk', 'Building QMK for RP2040.')
    from ..keyboard_firmware import file_hashes
    fw=compile_qmk(project,out/'firmware',tools)
    result.update(complete=True,method='promicro',firmware=fw['files'],
                  qmk_build=fw,output_hashes=file_hashes(project))
    finished=time.monotonic()
    result['seconds']=round(finished-start,2)
    result['timing_s']=dict(prepare=round(placed-start,2),route_refill=round(routed-placed,2),
                            checks=round(checked-routed,2),firmware=round(finished-checked,2))
    dump(out/'result.json',result)
    if not reporting() or not args.package:
        phase(None)
        print(f'Build complete. Review {out}/project, checks and firmware/firmware.uf2.')

    if args.package:
        cli=Path(tools['kicad_app'])/'Contents/MacOS/kicad-cli'
        stats=package(out,args.package,cli,handoff=handoff)
        phase(None)
        print(json.dumps(stats,indent=2))


def run(parser,args):
    try:
        build(args)
    except (ValueError,KeyError,RuntimeError,OSError,subprocess.SubprocessError) as error:
        parser.exit(1,str(error)+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    arguments(parser)
    run(parser,parser.parse_args())
