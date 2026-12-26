import csv
from pathlib import Path
import json
import pytest

from smilepcb.manufacturing import Part, assembly, verify_drill, prepare, check_reports
from smilepcb.sandwich import design, write_case


def part(ref, x=10, y=12, angle=-90, value="100nF", fp="Cap:C_0402"):
    return Part(ref, value, fp, x, y, angle, "bottom")


def board():
    return dict(SW1=part("SW1", 10, 10, 180, "MX hot-swap", "KeyboardParts:MX_HS"),
                C1=part("C1"), C2=part("C2", 12),
                TP1=part("TP1", fp="TestPoint:TestPoint_Pad_D1.0mm"),
                J_UDB=part("J_UDB", 36, 36, 180, "SM04B-SRSS-TB / complete UDB C5-JSH", "JST:SH"))


def positions(folder, parts):
    path = folder / "pos.csv"
    with path.open("w") as f:
        out = csv.writer(f)
        out.writerow(["Ref","Val","Package","PosX","PosY","Rot","Side"])
        for p in parts:
            out.writerow([p.ref,p.value,p.fp.split(":")[-1],p.x,-p.y,p.angle,p.side])
    return path


def rows(p):
    with p.open() as f:
        return list(csv.DictReader(f))


def test_assembly_keeps_native_axes_and_separates_mechanical(tmp_path):
    parts = board()
    native = positions(tmp_path, [p for p in parts.values() if p.ref != "TP1"])
    assembly(tmp_path, parts, native)
    bom = rows(tmp_path / "BOM.csv")
    cpl = rows(tmp_path / "CPL.csv")
    assert {r["Designator"] for r in cpl} == {"C1", "C2", "J_UDB"}
    assert {r["Comment"] for r in bom} == {"100nF", "SM04B-SRSS-TB"}
    assert {r["Designator"] for r in rows(tmp_path / "Manual.csv")} == {"SW1"}
    first = next(r for r in cpl if r["Designator"]=="C1")
    assert first["Layer"]=="Bottom" and float(first["Rotation"])==270
    assert (float(first["Mid X"]),float(first["Mid Y"]))==(10,-12)
    assert sum(int(r["Quantity"]) for r in bom) == len(cpl)


def test_wrong_cpl_or_duplicate_rejected(tmp_path):
    parts = board()
    for faulty in [part("C1", x=-10), parts["C2"]]:
        with pytest.raises(ValueError):
            assembly(tmp_path, parts, positions(tmp_path, [parts["C2"],faulty,parts["J_UDB"],parts["SW1"]]))


def test_wrong_drill_hits(tmp_path):
    path = tmp_path / "p.drl"
    path.write_text("M48\n; #@! TF.FileFunction,Plated,1,2,PTH\nMETRIC\nT1C0.200\n%\nG90\nG05\nT1\nX1.Y-2.\nM30\n")
    verify_drill(path, "PTH", [(1,2,.2)])
    for wrong in [[],[(1,2,.3)],[(1,2,.2)]*2,[(1,-2,.2)]]:
        with pytest.raises(ValueError):
            verify_drill(path,"PTH",wrong)


def test_no_package_for_incomplete_build_or_changed_board(tmp_path):
    root = tmp_path/"build"
    project = root/"finished/project"
    project.mkdir(parents=True)
    (project/"keyboard.kicad_pcb").write_text("replaced")
    for ok in (False, True):
        (root/"result.json").write_text(json.dumps({"complete":ok,"method":"spine-first","pcb_sha256":"0"*64}))
        with pytest.raises(ValueError,match="incomplete|keyboard.kicad_pcb"):
            prepare(root, tmp_path/"output")


def test_reports_gate_all_categories():
    erc = {"sheets":[{"violations":[]}]}
    drc = dict(violations=[], unconnected_items=[], schematic_parity=[])
    check_reports(erc,drc)
    for k in drc:
        with pytest.raises(ValueError):
            check_reports(erc, dict(drc, **{k:[{}]}))
    with pytest.raises(ValueError):
        check_reports({"sheets":[{"violations":[{"severity":"warning"}]}]},drc)


def test_case_uses_board_coordinates_and_rejects_collisions(tmp_path):
    parts = board()
    case = design(parts, (0,0,80,40), [])
    assert len(case["windows"])==1
    assert case["windows"][0] == (3,3,17,17)
    assert all(abs(x-36)>12 for x,y in case["holes"] if y>40)
    write_case(tmp_path, case)
    for name in ("Plate","Frame","Base"):
        assert (tmp_path/(name+".dxf")).read_text().endswith("EOF\n")
    with pytest.raises(ValueError):
        design(dict(parts,SW2=part("SW2",12,10,180,fp="KeyboardParts:MX_HS")), (0,0,80,40), [])
    with pytest.raises(ValueError):
        design(parts,(0,0,80,40),[(12,10)])
def test_case_stabilizer_web_and_south_port():
    parts = board()
    case = design(parts,(0,0,80,40),[(21.9,10)])
    assert len(case["windows"])==2 and len(case["frame"])==16
    assert min(min(abs(px-x) for x in (0,80)) if 0<py<40 else min(abs(py-y) for y in (0,40))
               for px,py in case["holes"])>4
    with pytest.raises(ValueError,match="JST"):
        design(dict(parts,J_UDB=part("J_UDB",36,10)),(0,0,80,40),[])
    with pytest.raises(ValueError,match="straight"):
        design(dict(parts,SW1=part("SW1",angle=7,fp="KeyboardParts:MX_HS")),(0,0,80,40),[])


def test_wrong_layers_and_gerber_origin(tmp_path):
    from smilepcb.manufacturing import verify_gerber
    path = tmp_path/"copper.gbr"
    valid = "%TF.SameCoordinates,Original*%\n%TF.FileFunction,Copper,L1,Top*%\n%MOMM*%\nX1Y2D01*\nM02*\n"
    path.write_text(valid)
    verify_gerber(path,"F.Cu")
    with pytest.raises(ValueError):
        verify_gerber(path,"B.Cu")
    for damaged in ("Original","MOMM","D01","M02"):
        path.write_text(valid.replace(damaged,""))
        with pytest.raises(ValueError):
            verify_gerber(path,"F.Cu")


def test_outside_build_no_overwrite_no_partial_output(tmp_path):
    from smilepcb.manufacturing import package
    import sys
    build = tmp_path/"build"
    build.mkdir()
    (build/"result.json").write_text('{"complete":false}')
    with pytest.raises(ValueError,match="outside"):
        package(build,build/"order")
    with pytest.raises(ValueError,match="incomplete"):
        package(build,tmp_path/"order",sys.executable)
    assert list(tmp_path.iterdir())==[build]
    (tmp_path/"order.zip").write_bytes(b"keep")
    with pytest.raises(ValueError,match="new output"):
        package(build,tmp_path/"order",sys.executable)
    assert (tmp_path/"order.zip").read_bytes()==b"keep"


def test_reject_input_with_same_counts_but_wrong_component(tmp_path):
    parts = board()
    native = positions(tmp_path, [p for p in parts.values() if p.ref!="TP1"])
    native.write_text(native.read_text().replace("100nF","10uF",1))
    with pytest.raises(ValueError,match="position"):
        assembly(tmp_path,parts,native)
def test_c5_mount_faces_rear_and_cable_stays_inside(tmp_path):
    case = design(board(),(0,0,80,40),[])
    mount = case["daughterboard"]
    x0,y0,x1,y1 = case["outer"]
    assert mount["holes"]==[(33,y0+4),(47,y0+4),(33,y0+16.5),(47,y0+16.5)]
    assert mount["width"]==18 and mount["depth"]==16.5
    assert min(min(abs(x-40) for x,y in case["holes"] if y<0),
               min(abs(x-36) for x,y in case["holes"] if y>40)) >= 15
    assert (29,y0) in case["frame"] and (51,y0) in case["frame"]
    assert case["pocket_end"]<y1-3 and case["pocket_end"]>40+10
    assert mount["plug_bottom"]>0 and mount["plug_top"]<case["port_layers"]*case["frame_mm"]
    assert mount["vertical_clearance"]>1
    write_case(tmp_path,case)
    def circles(filename):
        return (tmp_path/(filename+".dxf")).read_text().splitlines().count("CIRCLE")
    assert circles("Plate")==circles("Frame")==circles("Upper")==len(case["holes"])
    assert circles("Base")==len(case["holes"])+4
    assert "external" not in (tmp_path/"README.txt").read_text().lower()
    assert "UDB" in (tmp_path/"Case.scad").read_text()


@pytest.mark.parametrize("direction",["ROW2COL","COL2ROW"])
def test_matrix_uses_real_stripe_direction_and_positions(direction):
    from smilepcb.manufacturing import verify_matrix
    pins={("SW1","1"):"COL2",("SW1","2"):"KEY1"}
    a,b=("KEY1","ROW1") if direction=="ROW2COL" else ("ROW1","KEY1")
    pins.update({("D1","1"):a,("D1","2"):b})
    pos={"matrix":[1,2]}
    qmk={"layouts":{"LAYOUT":{"layout":[pos]}},"diode_direction":direction}
    verify_matrix(qmk,pins,1)
    pins[("D1","1")]=b
    with pytest.raises(ValueError,match="D1"):
        verify_matrix(qmk,pins,1)
    pins[("D1","1")]=a
    pos["matrix"]=[1,3]
    with pytest.raises(ValueError,match="SW1"):
        verify_matrix(qmk,pins,1)


def test_castellated_manual_assembly(tmp_path):
    from smilepcb.promicro.profile import MODULE
    from smilepcb.order_guide import supplies
    parts={"U_MCU":part("U_MCU",fp=MODULE,value="SparkFun Pro Micro RP2040"),
           "D1":part("D1",value="1N4148WS",fp="Diode_SMD:D_SOD-323")}
    (tmp_path/"Manufacturing").mkdir()
    stats=assembly(tmp_path,parts,positions(tmp_path,parts.values()))
    assert stats["manual"]==1 and stats["smt"]==1
    assert rows(tmp_path/"Manual.csv")[0]["Designator"]=="U_MCU"
    assert rows(tmp_path/"CPL.csv")[0]["Designator"]=="D1"
    extras=supplies(tmp_path,parts,dict(keys=1),None)
    assert "SparkFun" in extras and "JST" not in extras and "UDB" not in extras


@pytest.mark.parametrize("fp,value,net,first",[
    ("KeyboardParts:MINI_E","SK6812MINI-E Rev02","+5V_RGB","switched VDD"),
    ("LED_SMD:LED_SK6812MINI-E_3.2x2.8mm_P1.5mm_ReverseMount","SK6812MINI-E-012","GND","GND"),
])
def test_led_guide_checks_footprint_and_polarity(fp,value,net,first):
    from smilepcb.order_guide import led_instructions
    parts={"LED1":part("LED1",fp=fp,value=value)}
    label,sequence=led_instructions(parts,{"LED1":(0,0,net)},1)
    assert label==value and sequence.startswith(first)
    with pytest.raises(ValueError,match="LED1"):
        led_instructions(parts,{"LED1":(0,0,"wrong")},1)
