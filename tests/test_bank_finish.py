"""Closed-board bank transitions must preserve the previous accepted revision."""
from copy import deepcopy
from pathlib import Path
import time
from uuid import uuid4

import pytest

from smilepcb.keyboard_routing import field_contract as field, generated_provenance as provenance
from smilepcb.keyboard_routing.generation import generation_profile
from smilepcb.stm32 import bank_finish as stage


def setup_bank():
    exit_id = str(uuid4())
    col = dict(net="C", start=[10, 0], end=[10, 10], layer=0, width=150000,
               locked=False, **{"class": "PCB_TRACK"})
    ground = dict(col, net="GND")
    old = {"tracks": {"trunk": col, exit_id: col, "ground": ground,
                      "usb": dict(col, net="USB_DP")},
           "footprints": {"f": {"pads": [{"uuid": "pad", "net": "C"}]}}}
    with generation_profile("dsn-process-v2"):
        receipt = field.capture(old, {"complete": True, "scope": "matrix-with-controller",
            "owned_ids": ["trunk", exit_id], "roles": {"trunk": "column_trunk", exit_id: "column_access"},
            "terminals": {"pad": ["columns", "C"]}}, prerequisite_ids=["ground"])
    new = deepcopy(old)
    new["tracks"]["access"] = new["tracks"].pop(exit_id)
    new["tracks"]["return"] = new["tracks"].pop("ground")
    kwargs = dict(columns={"C"}, auxiliary=set(), owned={exit_id, "ground", "trunk"},
                  protected={"usb"}, exits={exit_id})
    return old, new, receipt, kwargs


def test_rebind_only_feeders_and_ground_on_the_completed_matrix():
    old, new, receipt, kwargs = setup_bank()
    former = deepcopy(receipt)
    result = stage.change_bank(old, new, receipt, **kwargs)
    assert receipt == former
    assert result["roles"] == {"trunk": "column_trunk", "access": "column_access"}
    assert set(result["prerequisite_tracks"]) == {"return"}
    assert field.retired_ids(result) == kwargs["exits"]
    assert field.validate(new, result) == ["access", "return", "trunk"]


@pytest.mark.parametrize("damage", ["unowned", "locked", "protected", "trunk", "plane", "lost",
                                    "pad", "extra", "left", "scope", "profile", "role"])
def test_bank_rejects_bad_transitions(damage):
    old, new, receipt, kwargs = setup_bank()
    exit_id, = kwargs["exits"]
    if damage == "unowned":
        kwargs["owned"].remove(exit_id)
    elif damage == "locked":
        old["tracks"][exit_id]["locked"] = True
        receipt["tracks"][exit_id]["locked"] = True
        receipt["tracks"]["trunk"]["locked"] = True
    elif damage == "protected":
        kwargs["protected"].add("ground")
    elif damage == "trunk":
        new["tracks"]["replacement"] = new["tracks"].pop("trunk")
    elif damage == "plane":
        old["tracks"]["ground"]["net"] = "VCC"
        receipt["prerequisite_tracks"]["ground"]["net"] = "VCC"
        new["tracks"]["return"]["net"] = "VCC"
        kwargs["auxiliary"].add("VCC")
    elif damage == "lost":
        del new["tracks"]["return"]
    elif damage == "pad":
        new["footprints"]["f"]["pads"][0]["net"] = "other"
    elif damage == "extra":
        new["tracks"]["unexpected"] = dict(new["tracks"]["access"], net="RGB_DATA")
    elif damage == "left":
        kwargs["columns"] = {"other"}
    elif damage == "scope":
        receipt["scope"] = "key-field"
        receipt["retired_source_ids"] = []
    elif damage == "profile":
        receipt["generation_profile"] = "native"
    elif damage == "role":
        receipt["roles"][exit_id] = "column_trunk"
    with pytest.raises(ValueError):
        stage.change_bank(old, new, receipt, **kwargs)


@pytest.mark.parametrize("failed", [stage.BOARD, stage.MARKER, stage.LEDGER])
def test_interrupted_promotion_restores_all_files(tmp_path, monkeypatch, failed):
    src, trial = tmp_path / "source", tmp_path / "branch"
    src.mkdir()
    trial.mkdir()
    names = [stage.BOARD, stage.MARKER, stage.LEDGER]
    for name in names:
        (src / name).write_bytes(b"old")
        (trial / name).write_bytes(b"new")
    replace = Path.replace

    def interrupt(file, dest):
        if file.name == failed:
            raise OSError("promotion interrupted")
        return replace(file, dest)

    monkeypatch.setattr(Path, "replace", interrupt)
    with pytest.raises(OSError):
        stage.promote(src, trial, time.perf_counter() + 10)
    assert all((src / name).read_bytes() == b"old" for name in names)


@pytest.mark.parametrize("case", ["valid", "timeout", "skip", "gap", "usb", "warning", "unproved", "no_time", "expiry_during_promotion"])
@pytest.mark.parametrize("tidy", [False, True])
def test_only_publish_a_proven_copy(tmp_path, monkeypatch, case, tidy):
    from smilepcb import lab_tools
    src = tmp_path / "original"
    src.mkdir()
    names = [stage.BOARD, stage.MARKER, stage.LEDGER]
    for name in names:
        (src / name).write_bytes(b"original")
    entry = dict(copper_layers=2, pad_group_gaps=0, usb_lengths_mm={"D+": 7.3})
    result = dict(entry, matrix_field_preserved=True, all_pin_nets_match=True,
                  all_key_and_led_centres_match=True)
    clean = {k: dict(exit_code=0, severity={}, schematic_parity=0, unconnected_items=0)
             for k in ("erc", "drc")}

    def run(script, request, log, **kwargs):
        trial = Path(request["board"]).parent
        assert trial != src
        assert request['tidy'] is tidy
        assert trial.parent.name == ('corner-cleanup' if tidy else 'bank-reflow')
        for name in names:
            (trial / name).write_bytes(b"candidate")
        if case == "timeout":
            raise TimeoutError("test")
        return {"accepted": case != "skip"}

    def recorded(*args, **kwargs):
        if case == "unproved":
            raise ValueError("foreign object removed")

    def verify(path):
        if case == "usb":
            return dict(result, usb_lengths_mm={"D+": 7.2})
        if case == "gap":
            return dict(result, pad_group_gaps=1)
        return result

    report = deepcopy(clean)
    if case == "warning":
        report["drc"]["severity"] = {"warning": 1}
    monkeypatch.setattr(lab_tools, "worker", run)
    monkeypatch.setattr(lab_tools, "rule_checks", lambda *a, **k: report)
    monkeypatch.setattr(provenance, "generated_ids", lambda _: [])
    monkeypatch.setattr(provenance, "inventory", lambda _: {})
    monkeypatch.setattr(provenance, "record_creation", recorded)
    deadline = time.perf_counter() + (5 if case == "no_time" else 300)
    if case == "expiry_during_promotion":
        # Expire after the first real rename, before the next receipt can move.
        from types import SimpleNamespace
        def now():
            return deadline if (src / stage.MARKER).read_bytes() == b"candidate" else deadline - 300
        monkeypatch.setattr(stage, "time", SimpleNamespace(perf_counter=now))
    actual, checks, status = stage.finish(src, tmp_path, entry, clean, protected=[],
                                           deadline=deadline, verify=verify, tidy=tidy)
    assert status["accepted"] is (case == "valid")
    assert checks == clean and actual == (result if case == "valid" else entry)
    expect = b"candidate" if case == "valid" else b"original"
    assert all((src / name).read_bytes() == expect for name in names)



@pytest.mark.parametrize("sign", (-1, 1))
@pytest.mark.parametrize("dy", (-11, 11))
def test_steep_takeoff_can_return_before_a_blocked_end(sign, dy):
    from smilepcb.keyboard_routing.bank_reflow_geometry import vertical_bridges
    start, end = (31, 10), (31 + 4*sign, 10+dy)
    plans = list(vertical_bridges(start, end, sign, 2))
    assert plans
    for via, landing, bend in plans:
        assert via[1] == start[1] and via[0] == landing[0] == bend[0]
        assert abs(bend[0]-end[0]) == abs(bend[1]-end[1]) > 0
        assert 0 < abs(landing[1]-via[1]) <= abs(bend[1]-via[1]) < abs(dy)
        assert (landing[1]-via[1])*dy > 0
    assert any(v != b for _, v, b in plans)
    assert any(v == b for _, v, b in plans)


@pytest.mark.parametrize("face", ["F.Cu", "B.Cu"])
def test_wide_banks_hint_uses_row_pad_face_only_when_unambiguous(face):
    from smilepcb.stm32.generate import _prefer_front
    other = "B.Cu" if face == "F.Cu" else "F.Cu"
    cfg = dict(layout=dict(matrix_style="ordered", rgb=True, cols=11, rows=4),
               parts=[dict(region="matrix", nets={"1": "ROW3"}, side=face),
                      dict(region="rgb", nets={"1": "RGB_DATA"}, side=face)])
    assert _prefer_front(cfg, coherent=True) == (face == "F.Cu")
    assert _prefer_front(cfg) == (face != "F.Cu")
    cfg["parts"].append(dict(region="matrix", nets={"1": "ROW4"}, side=other))
    assert _prefer_front(cfg, coherent=True) == _prefer_front(cfg)
    cfg["parts"].pop()
    cfg["layout"]["cols"] = 4
    assert _prefer_front(cfg, coherent=True) == _prefer_front(cfg)
