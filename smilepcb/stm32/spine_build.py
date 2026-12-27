"""Fresh build using the pin-bank planner and the standard qualification tools."""
import csv
import shutil
import subprocess
import json
from pathlib import Path
from time import perf_counter

from ..build_progress import phase
from ..keyboard_build import export_netlist, write_schematic
from ..keyboard_firmware import compile_qmk, digest, write_qmk
from ..keyboard_libraries import create_libraries
from ..keyboard_process import project_settings
from ..keyboard_routing.generated_provenance import record_creation
from ..lab_tools import rule_checks, worker
from ..routing_checks import require_clean_rules
from ..keyboard_routing.spine_plan import NoControllerBay, SpineUnavailable
from .spine_cells import compose


def build(layout, out, input_hashes, tools, args):
    phase('layout')
    started = perf_counter()
    frame = getattr(args, 'inset_frame', None)
    if frame:
        cfg = compose(layout, inset_bay=True)
    else:
        try:
            cfg = compose(layout)
        except NoControllerBay:
            if not getattr(args, 'auto_route', False):
                raise
            cfg = compose(layout, inset_bay=True)
    if getattr(args, 'bottom_smt', False):
        from .single_side import prepare
        prepare(cfg)
    inset = cfg.get('spine_plan', {}).get('inset', False)
    if inset:
        compiler = shutil.which('c++')
        if not compiler:
            raise SpineUnavailable('Inset routing requires a C++17 compiler')
    if frame:
        from .frame import fit_frame
        frame_file = out/'inputs'/'frame.json'
        frame_file.write_bytes(Path(frame).read_bytes())
        fit_frame(cfg,json.loads(frame_file.read_bytes()))
        input_hashes = {**input_hashes,'frame.json':digest(frame_file)}
    project = out/'finished'/'project'
    project.mkdir(parents=True)
    name = 'keyboard'
    board = project/'keyboard.kicad_pcb'
    for filename in input_hashes:
        (project/filename).write_bytes((out/'inputs'/filename).read_bytes())
    write_schematic(project, cfg, create_libraries(project))
    (project/'keyboard.kicad_pro').write_text(json.dumps(project_settings(args.process_profile)))
    pins, paths, fields = export_netlist(project, out/'netlist.xml', name)
    for part in cfg['parts']:
        ref = part['ref']
        if not ref.startswith('#'):
            part['nets'] = {pin: net for (label,pin),net in pins.items() if label == ref}
    (project/'.smilepcb-keyboard.json').write_text(json.dumps(cfg, indent=2)+'\n')
    with (project/'BOM.csv').open('w', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['Reference','Value','Footprint'])
        writer.writerows((p['ref'],p['value'],p['footprint']) for p in cfg['parts']
                         if not p['ref'].startswith('#'))
    write_qmk(project,cfg)
    request = dict(project=str(project), cfg=cfg, fields=fields, paths=paths,
                   usb_max_length_nm=args.usb_max_length_nm,
                   budget_s=min(300,args.completion_budget_s))
    phase('route')
    begin_route = perf_counter()
    if inset:
        helper = out/'channel-solver'
        subprocess.run([compiler, '-std=c++17', '-O3', str(Path(__file__).with_name('channel.cpp')),
                        '-o', str(helper)], check=True, timeout=60)
        request['channel_solver'] = str(helper.resolve())
    routing = worker(Path(__file__).with_name('spine_native.py'),request,out/'routing.log',
                     timeout_s=request['budget_s']+10)
    if 'unavailable' in routing:
        raise SpineUnavailable(routing['unavailable'])
    end_route = perf_counter()
    record_creation(board,{},creator='spine-first')
    phase('checks')
    rules = rule_checks(project,out/'checks',name,timeout_s=240,
                        handoff=getattr(args, 'check_handoff', None))
    try:
        require_clean_rules(rules)
    except ValueError as error:
        erc, drc = rules['erc'], rules['drc']
        if (not any(erc.values()) and not drc['schematic_parity'] and
                (drc['unconnected_items'] or drc['severity'])):
            raise SpineUnavailable(str(error)) from error
        raise
    if routing['pad_gaps']:
        raise SpineUnavailable(f"Unconnected copper: {routing['pad_gaps']}")
    phase('qmk')
    begin_firmware = perf_counter()
    compiler = compile_qmk(project,out/'firmware',tools)
    result = dict(complete=True, project=str(project), method='spine-first', input_sha256=input_hashes,
                  pcb_sha256=digest(board), routing=routing, rules=rules,
                  firmware=compiler, elapsed_s=perf_counter()-started,
                  route_s=end_route-begin_route, checks_s=begin_firmware-end_route)
    if inset:
        result['placement'] = 'inset'
    (out/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    return result
