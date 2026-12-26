"""Build a local prototype handoff from a completed SmilePCB run."""

import csv
from collections import Counter, defaultdict
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import zipfile

import sexpdata

from . import sandwich
from .promicro.profile import MODULE, PROFILE as MODULE_PROFILE

BOARD = "keyboard.kicad_pcb"
LAYERS = {"F.Cu": "Copper,L1,Top", "B.Cu": "Copper,L2,Bot", "Edge.Cuts": "Profile,NP"}
for layer, function in (("Mask","Soldermask"), ("Paste","Paste"), ("Silkscreen","Legend")):
    LAYERS["F."+layer] = function+",Top"
    LAYERS["B."+layer] = function+",Bot"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def dump(path, obj):
    path.write_text(json.dumps(obj, indent=2, sort_keys=True)+"\n", encoding="utf-8")


def verify(path, expected):
    require(path.is_file() and sha(path) == expected, f"Missing or changed {path.name}")


def prepare(build, out):
    """Use a fixed allowlist. Never follow paths recorded in a run log."""
    receipt = read(build/"result.json")
    require(receipt.get("complete") is True, "Build is incomplete")
    module = receipt.get("method") == "promicro"
    proj = (build if module else build/"finished")/"project"
    image = "uf2" if module else "bin"
    filename = "firmware."+image
    spine = receipt.get("method") == "spine-first"
    hashes = receipt.get("output_hashes", {})
    pcb_hash = receipt.get("pcb_sha256") if spine else hashes.get(BOARD)
    verify(proj/BOARD, pcb_hash)
    require(not any(f.is_symlink() for f in (build/"finished", proj, *proj.rglob("*"))),
            "Project contains symlinks")
    fw = receipt["qmk_build" if module else "firmware"]
    require(fw["clean_build"] and fw["exit_code"] == 0, "A successful QMK build is required")
    base = build if spine or module else build/"finished"
    require(not (base/"firmware").is_symlink() and not (base/"firmware"/filename).is_symlink(),
            "Invalid firmware directory")
    binary = fw["files"][image]
    source_hashes = fw["source_hashes"]
    require({"keyboard.json","keymaps/default/keymap.c"} <= source_hashes.keys(), "Missing QMK sources")
    dest = out/"KiCad"
    dest.mkdir(parents=True)
    for name in [BOARD,"keyboard.kicad_sch","keyboard.kicad_pro","controller.kicad_sch",
                 "matrix.kicad_sch","BOM.csv","keyboard.json","layout.kle.json","sym-lib-table",
                 "fp-lib-table","component-sources.json","KeyboardParts.kicad_sym","LICENSE-marbastlib"]:
        shutil.copyfile(proj/name, dest/name)
    for name in ["matrix-map.json","rgb.kicad_sch","controller-source.json","README-Le-Chiffre.md",
                 "LICENSE-Le-Chiffre-CERN-OHL-W-2.0"]:
        if (proj/name).is_file():
            shutil.copyfile(proj/name, dest/name)
    for lib in ("KeyboardParts.pretty","PublicController.pretty"):
        if (proj/lib).is_dir():
            (dest/lib).mkdir()
            for f in (proj/lib).glob("*.kicad_mod"):
                shutil.copyfile(f,dest/lib/f.name)
    verify(dest/BOARD, pcb_hash)
    for name in ("layout.kle.json","keyboard.json"):
        verify(dest/name, (receipt["input_sha256"] if spine else hashes)[name])
    for f in dest.iterdir():
        if f.is_file() and f.name in hashes:
            verify(f, hashes[f.name])
    for f in (proj/"qmk").rglob("*"):
        if not f.is_file():
            continue
        name = f.relative_to(proj/"qmk").as_posix()
        require(name in source_hashes, "Unexpected QMK source")
        output = dest/"qmk"/name
        output.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(f,output)
        verify(output, source_hashes[name])
    require(len(source_hashes)==sum(p.is_file() for p in (dest/"qmk").rglob("*")), "QMK source missing")
    (out/"Firmware").mkdir()
    target = out/"Firmware"/filename
    shutil.copyfile(base/"firmware"/filename,target)
    verify(target,binary["sha256"])
    require(target.stat().st_size == binary["bytes"] > 0, "Invalid binary length")
    cfg = read(dest/"qmk/keyboard.json")
    if module:
        require(cfg["processor"]=="RP2040" and cfg["bootloader"]=="rp2040"
                and read(dest/"keyboard.json")["profile"]==MODULE_PROFILE,
                "Expected the castellated RP2040 profile and UF2 bootloader")
        for name,expected in hashes.items():
            if name.endswith((".kicad_sch",".kicad_sym",".kicad_mod",".kicad_pro")) or name=="matrix-map.json":
                require(not Path(name).is_absolute() and ".." not in Path(name).parts, "Invalid project path")
                verify(dest/name,expected)
    else:
        require(cfg["processor"]=="STM32F072" and cfg["bootloader"]=="stm32-dfu"
                and cfg["diode_direction"]=="COL2ROW", "Unsupported hardware or bootloader")
    return pcb_hash, binary["sha256"]


@dataclass(frozen=True)
class Part:
    ref: str
    value: str
    fp: str
    x: float
    y: float
    angle: float
    side: str

    @property
    def kind(self):
        if self.fp.startswith("TestPoint:"):
            return "test"
        if self.fp in (MODULE,"KeyboardParts:MX_HS") or self.fp.startswith("KeyboardParts:STAB_"):
            return "manual"
        return "smt"

    def world(self, x, y):
        a = math.radians(self.angle)
        return (self.x+x*math.cos(a)+y*math.sin(a), self.y-x*math.sin(a)+y*math.cos(a))


def children(node, name):
    return [k for k in node if isinstance(k,list) and str(k[0])==name]


def field(node, name, default=None):
    rows = children(node,name)
    return rows[0][1:] if rows else default


def outline(board):
    lines = [obj for obj in board if isinstance(obj,list) and str(obj[0]).startswith("gr_")
             and field(obj,"layer")==["Edge.Cuts"]]
    require(len(lines)==4 and all(str(l[0])=="gr_line" for l in lines),
            "Case requires four straight outer edges")
    points = Counter(tuple(field(l,t)) for l in lines for t in ("start","end"))
    xs,ys = zip(*points)
    require(len(points)==4 and set(points.values())=={2} and len(set(xs))==len(set(ys))==2
            and all(sum(a==b for a,b in zip(field(l,"start"),field(l,"end")))==1 for l in lines),
            "Case requires an axis-aligned rectangular PCB")
    return (min(xs), min(ys), max(xs), max(ys))


def verify_matrix(qmk, nets, count):
    """Check physical polarity and coordinates against the actual compiled key order."""
    layout = qmk["layouts"]["LAYOUT"]["layout"]
    direction = qmk["diode_direction"]
    require(direction in ("ROW2COL","COL2ROW") and len(layout)==count, "Invalid QMK matrix")
    seen = set()
    for i,k in enumerate(layout,1):
        row,col = k["matrix"]
        require((row,col) not in seen, "Duplicate QMK coordinate")
        seen.add((row,col))
        node = "KEY"+str(i)
        diode = ("ROW"+str(row),node)
        if direction=="ROW2COL":
            diode = diode[::-1]
        for ref,expected in [(f"D{i}",diode),(f"SW{i}",("COL"+str(col),node))]:
            require(all(nets.get((ref,str(n)))==net for n,net in enumerate(expected,1)),
                    f"PCB and QMK matrix disagree at {ref}")


def inspect(project, with_case):
    board = sexpdata.loads((project/BOARD).read_text(encoding="utf-8"))
    require([l[1] for l in field(board,"layers") if str(l[1]).endswith(".Cu")]==["F.Cu","B.Cu"],
            "Expected a two-layer board")
    thickness = field(field(board,"general"),"thickness")[0]
    require(thickness==1.6,"Expected 1.6 mm PCB")
    require(any(children(z,"filled_polygon") for z in children(board,"zone")), "Unfilled PCB")
    parts, stabs, pins, nets = {}, [], {}, {}
    drills = {"PTH":[(*field(v,"at"),field(v,"drill")[0]) for v in children(board,"via")], "NPTH":[]}
    for fp in children(board,"footprint"):
        props = {k[1]:k[2] for k in children(fp,"property")}
        ref = props["Reference"]
        require(ref not in parts and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]*",ref), "Invalid or duplicate reference")
        x,y,*a = field(fp,"at")
        p = parts[ref] = Part(ref,props["Value"],fp[1],x,y,a[0] if a else 0,
                              {"F.Cu":"top","B.Cu":"bottom"}[field(fp,"layer")[0]])
        attrs = set(map(str,field(fp,"attr",[])))
        require("dnp" not in attrs and (p.kind!="smt" or "smd" in attrs), f"Unsupported assembly part {ref}")
        for pad in children(fp,"pad"):
            px,py = p.world(*field(pad,"at")[:2])
            drill = field(pad,"drill")
            if drill:
                require(len(drill)==1 and isinstance(drill[0],(int,float)), "Slotted or offset drill")
                drills["NPTH" if str(pad[2])=="np_thru_hole" else "PTH"].append((px,py,drill[0]))
            if pad[1] and re.fullmatch(r"(D|SW)\d+",ref):
                net = field(pad,"net",[""])[0]
                require(nets.setdefault((ref,pad[1]),net)==net, f"Conflicting pad nets at {ref}")
            if pad[1]=="1":
                pins[ref]=(px,py,field(pad,"net",[""])[0])
        if with_case and ref.startswith("STAB"):
            offsets = {field(k,"at")[0] for k in children(fp,"pad")}
            require(len(offsets)==2 and p.angle%180==0, f"Unsupported stabilizer {ref}")
            stabs.extend(p.world(dx,0) for dx in sorted(offsets))
    with (project/"BOM.csv").open(newline="",encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    require(len(rows)==len(parts) and {(r["Reference"],r["Value"],r["Footprint"]) for r in rows}
            =={(p.ref,p.value,p.fp) for p in parts.values()}, "PCB and source BOM differ")
    cfg = read(project/"keyboard.json")
    keymap = (project/"qmk/keymaps/default/keymap.c").read_text(encoding="utf-8")
    keys = re.sub(r"\s+", "", ",".join(cfg["keycodes"]))
    require("LAYOUT("+keys+")" in re.sub(r"\s+", "", keymap), "Config and QMK keymap differ")
    switches = sum(p.fp=="KeyboardParts:MX_HS" for p in parts.values())
    require(len(cfg["keycodes"])==switches>0 and
            sum(ref.startswith("LED") for ref in parts)==(switches if cfg.get("rgb") else 0),
            "Unexpected key or LED count")
    verify_matrix(read(project/"qmk/keyboard.json"),nets,switches)
    if cfg["profile"]==MODULE_PROFILE:
        require(not with_case, "Case export requires the STM32 daughterboard profile")
        m = parts["U_MCU"]
        require(m.fp==MODULE and m.side=="top" and m.value=="SparkFun Pro Micro RP2040"
                and "J_UDB" not in parts and ("U_SCAN" in parts)==cfg["rgb"],
                "Unexpected module, scan or USB interface")
    else:
        require(parts["U_MCU"].value=="STM32F072CBT6" and parts["J_UDB"].value.startswith("SM04B-SRSS-TB")
                and {pins[p.ref][2] for p in parts.values() if p.kind=="test"} >=
                {"+3V3","GND","BOOT0","NRST"}, "Unknown USB or programming interface")
    case = sandwich.design(parts, outline(board), stabs) if with_case else None
    return parts, pins, drills, case


def write_csv(path, header, rows):
    with path.open("w",newline="",encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)


def natural(text):
    return [int(s) if s.isdigit() else s for s in re.split(r"(\d+)",text)]


def assembly(folder, parts, native):
    with native.open(newline="",encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    pos = {r["Ref"]:r for r in rows}
    require(len(pos)==len(rows) and set(pos)=={p.ref for p in parts.values() if p.kind!="test"},
            "KiCad positions and PCB population differ")
    groups, cpl, hand = defaultdict(list), [], []
    for ref in sorted(pos,key=natural):
        p,r = parts[ref],pos[ref]
        require(p.side==r["Side"] and p.value==r["Val"] and p.fp.split(":")[-1]==r["Package"]
                and abs(float(r["PosX"])-p.x)<.00001 and abs(float(r["PosY"])+p.y)<.00001
                and abs(math.remainder(float(r["Rot"])-p.angle,360))<.00001, f"Wrong position for {ref}")
        if p.kind=="manual":
            hand.append([ref,p.value,p.fp,p.side.title()])
            continue
        value = p.value.split(" / ")[0] if ref=="J_UDB" else p.value
        groups[value,r["Package"]].append(ref)
        cpl.append([ref,r["PosX"],r["PosY"],p.side.title(),float(r["Rot"])%360])
    write_csv(folder/"BOM.csv",["Comment","Designator","Footprint","Quantity"],
              ([v,", ".join(refs),fp,len(refs)] for (v,fp),refs in groups.items()))
    write_csv(folder/"CPL.csv",["Designator","Mid X","Mid Y","Layer","Rotation"],cpl)
    write_csv(folder/"Manual.csv",["Designator","Part","Footprint","Side"],hand)
    return dict(smt=len(cpl),lines=len(groups),manual=len(hand),sides=dict(Counter(r[3] for r in cpl)))


def verify_drill(path, kind, expected):
    text = path.read_text()
    fn = "Plated,1,2,PTH" if kind=="PTH" else "NonPlated,1,2,NPTH"
    require(text.startswith("M48") and "TF.FileFunction,"+fn in text and "\nMETRIC\n" in text
            and "\nG90\n" in text and text.rstrip().endswith("M30"), f"Invalid {kind} file")
    tools = dict(re.findall(r"^T(\d+)C([\d.]+)$",text,re.M))
    hits = []
    diameter = None
    for line in text.splitlines():
        if re.fullmatch(r"T\d+",line):
            diameter = float(tools[line[1:]])
        elif line.startswith(("X","Y")):
            m = re.fullmatch(r"X(-?[\d.]+)Y(-?[\d.]+)",line)
            require(m and diameter is not None, "Unsupported Excellon command")
            hits.append((float(m[1]),-float(m[2]),diameter))
    # KiCad emits drill coordinates to the nearest micron, including half-way ties.
    by_x = defaultdict(list)
    for x,y,d in expected:
        by_x[round(x*1000)].append((x,y,d))
    require(len(hits)==len(expected)>0, f"Wrong {kind} hole count")
    for x,y,d in hits:
        for i in [round(x*1000)+n for n in (0,-1,1)]:
            hit = next((h for h in by_x[i] if abs(x-h[0])<=.000501 and abs(y-h[1])<=.000501
                        and abs(d-h[2])<=.000501),None)
            if hit:
                by_x[i].remove(hit)
                break
        else:
            raise ValueError(f"{kind} hole mismatch at {x}, {y}, diameter {d}")


def check_reports(erc,drc):
    counts = dict(erc=sum(len(s["violations"]) for s in erc["sheets"]), drc=len(drc["violations"]),
                  opens=len(drc["unconnected_items"]), parity=len(drc["schematic_parity"]))
    require(erc["sheets"] and not any(counts.values()), f"KiCad checks failed {counts}")
    return counts
def pack_zip(path, files, root):
    with zipfile.ZipFile(path, "x", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(files):
            if f.is_file():
                z.write(f,f.relative_to(root))
    with zipfile.ZipFile(path) as z:
        require(z.namelist() and z.testzip() is None, f"Bad ZIP {path.name}")


def stencil_board(project, work, parts):
    """Use a throwaway plot input, never edit the qualified board or Gerbers."""
    board = sexpdata.loads((project/BOARD).read_text(encoding="utf-8"))
    for fp in children(board,"footprint"):
        ref = next(p[2] for p in children(fp,"property") if p[1]=="Reference")
        if parts[ref].kind=="manual":
            for pad in children(fp,"pad"):
                layers = children(pad,"layers")[0]
                layers[:] = [l for l in layers if l not in ("F.Paste","B.Paste")]
    target = work/"stencil.kicad_pcb"
    target.write_text(sexpdata.dumps(board),encoding="utf-8")
    return target


def verify_gerber(path, layer):
    text = path.read_text(encoding="utf-8")
    require(all(s in text for s in ("%TF.FileFunction,"+LAYERS[layer]+"*%",
            "%MOMM*%", "%TF.SameCoordinates,Original*%")) and text.rstrip().endswith("M02*"),
            f"Bad Gerber {layer}")
    if layer in ("F.Cu","B.Cu","Edge.Cuts"):
        require("D01*" in text, f"Empty layer {layer}")
    return text


def kicad_environment(cli, work, project):
    from .lab_tools import scoped_footprint_table
    env = os.environ.copy()
    support = Path(cli).resolve().parent.parent/"SharedSupport"
    if not (support/"template/fp-lib-table").is_file():
        return env
    config = work/"config"/"10.0"
    config.mkdir(parents=True)
    env.update(KICAD_CONFIG_HOME=str(config.parent), XDG_CACHE_HOME=str(work/"cache"),
               KICAD10_FOOTPRINT_DIR=str(support/"footprints"), KICAD10_SYMBOL_DIR=str(support/"symbols"))
    shutil.copyfile(support/"template/sym-lib-table", config/"sym-lib-table")
    (config/"fp-lib-table").write_text(scoped_footprint_table(project,project/BOARD,support=support))
    return env


def run_tool(env, kicad, cwd, *args):
    run = subprocess.run([kicad,*args], cwd=cwd, env=env, capture_output=True, text=True, timeout=300)
    if run.returncode:
        raise ValueError(f"KiCad {' '.join(args[:3])} failed ({run.returncode})\n"
                         + (run.stdout + run.stderr)[-1000:])
    return run.stdout.strip()


def export(kicad, stage, work, parts, drills, *, handoff=None):
    from .check_handoff import FLAGS, BOARD_FLAGS, fingerprint
    project, reports, fab = (stage/k for k in ("KiCad","Reports","Manufacturing"))
    reports.mkdir()
    fab.mkdir()
    from functools import partial
    env = kicad_environment(kicad,work,project)
    execute = partial(run_tool, env)
    version = execute(kicad,project,"version")
    require(version.startswith("10."), "Use KiCad 10 for this export")
    start = time.perf_counter()
    key = fingerprint(project,kicad,env) if handoff is not None and "KICAD_CONFIG_HOME" in env else None
    previous = handoff.matching(key) if handoff is not None else None
    if previous:
        for name,data in zip(("ERC.json","DRC.json"),previous,strict=True):
            (reports/name).write_bytes(data)
    else:
        execute(kicad,project,"sch","erc",*FLAGS,"-o","../Reports/ERC.json","keyboard.kicad_sch")
        execute(kicad,project,"pcb","drc",*FLAGS,*BOARD_FLAGS,"-o","../Reports/DRC.json",BOARD)
    erc = read(reports/"ERC.json")
    check_reports(erc,read(reports/"DRC.json"))
    checked = time.perf_counter()
    # Never substitute a cached report for an independent zone refill on the
    # final export copy, even when all of the source files were identical.
    execute(kicad,project,"pcb","drc",*FLAGS,*BOARD_FLAGS,"--refill-zones",
            "-o","../Reports/DRC-refill.json",BOARD)
    checks = check_reports(erc,read(reports/"DRC-refill.json"))
    refilled = time.perf_counter()
    if previous:
        require(key == fingerprint(project,kicad,env), "KiCad inputs changed during order validation")
    from .build_progress import phase
    phase("export")
    validation = dict(reused=bool(previous),inputs_sha256=key,
                      saved_s=round(checked-start,3),refill_s=round(refilled-checked,3))
    execute(kicad,project,"pcb","export","pos","--format","csv","--units","mm","--side","both",
            "--exclude-dnp","-o","../Reports/KiCad-positions.csv",BOARD)
    population = assembly(fab,parts,reports/"KiCad-positions.csv")
    plots = work/"plots"
    plots.mkdir()
    layers = [s for s in LAYERS if not s.endswith(".Paste")]
    execute(kicad,project,"pcb","export","gerbers","-l",",".join(layers),"--no-protel-ext",
            "-o",str(plots)+os.sep,BOARD)
    execute(kicad,project,"pcb","export","drill","--format","excellon","--excellon-separate-th",
            "--excellon-units","mm","-o",str(plots)+os.sep,BOARD)
    files = []
    for layer in layers:
        path = plots/("keyboard-"+layer.replace(".","_")+".gbr")
        verify_gerber(path,layer)
        files.append(path)
    for kind,hits in drills.items():
        path = plots/("keyboard-"+kind+".drl")
        verify_drill(path,kind,hits)
        files.append(path)
    pack_zip(fab/"Gerber.zip",files,plots)
    source = stencil_board(project,work,parts)
    execute(kicad,work,"pcb","export","gerbers","-l","F.Paste,B.Paste","--no-protel-ext",
            "-o",str(plots)+os.sep,source.name)
    files = []
    for side,letter in [("top","F"),("bottom","B")]:
        path = plots/("stencil-"+letter+"_Paste.gbr")
        text = verify_gerber(path,letter+".Paste")
        plotted = set(re.findall(r"%TO\.C,([^*]+)\*%",text))
        require(plotted=={p.ref for p in parts.values() if p.side==side and p.kind=="smt"},
                "Paste mask and CPL disagree on "+side)
        files.append(path)
    pack_zip(fab/"Stencil.zip",files,plots)
    return dict(kicad=version,checks=checks,validation=validation,assembly=population,
                holes={k:len(v) for k,v in drills.items()},gerber_layers=layers)


def check_destination(build, output):
    build, output = Path(build).resolve(), Path(output).absolute()
    archive = output.with_name(output.name+".zip")
    require(not output.resolve().is_relative_to(build), "Keep the package outside the original build")
    require(not os.path.lexists(output) and not os.path.lexists(archive), "Choose a new output name")
    require(not build.is_relative_to(output.resolve()) and build != archive.resolve(),
            "Use separate build and package paths")
    return build,output,archive


def package(build, output, kicad="kicad-cli", with_case=False, *, handoff=None):
    """Publish a directory and an identical archive after all validations pass."""
    from .order_guide import guide
    from .build_progress import phase
    phase("refill")
    build, output, archive = check_destination(build,output)
    output.parent.mkdir(parents=True,exist_ok=True)
    executable = shutil.which(str(kicad))
    require(executable,"Cannot find KiCad CLI")
    with tempfile.TemporaryDirectory(dir=output.parent,prefix=".smilepcb-") as name:
        work = Path(name)
        stage = work/"handoff"
        project = stage/"KiCad"
        board_hash, firmware_hash = prepare(build,stage)
        parts,pins,drills,case = inspect(project,with_case)
        stats = export(str(Path(executable).resolve()),stage,work,parts,drills,handoff=handoff)
        (project/"keyboard.kicad_prl").unlink(missing_ok=True)
        verify(project/BOARD,board_hash)
        module = parts["U_MCU"].fp==MODULE
        filename = "firmware.uf2" if module else "firmware.bin"
        verify(stage/"Firmware"/filename,firmware_hash)
        if case:
            sandwich.write_case(stage/"Case",case)
        stats.update(pcb_sha256=board_hash,firmware_sha256=firmware_hash,
                     keys=sum(p.fp=="KeyboardParts:MX_HS" for p in parts.values()),
                     leds=sum(k.startswith("LED") for k in parts),case_included=bool(case),
                     controller=parts["U_MCU"].value,firmware=filename,
                     unassigned=read(project/"keyboard.json")["keycodes"].count("KC_NO"),
                     hardware_tested=False)
        guide(stage,stats,parts,pins,case)
        dump(stage/"manifest.json",stats)
        files = sorted(f for f in stage.rglob("*") if f.is_file())
        sums = stage/"SHA256SUMS"
        sums.write_text("".join(f"{sha(f)}  {f.relative_to(stage).as_posix()}\n" for f in files))
        pack_zip(work/"handoff.zip",files+[sums],stage)
        os.link(work/"handoff.zip",archive)
        try:
            stage.rename(output)
        except OSError:
            archive.unlink()
            raise
    return stats
