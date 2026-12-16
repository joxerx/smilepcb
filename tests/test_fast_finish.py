"""Batch polish must never promote an unchecked or partly modified PCB."""
import time

import pytest

from smilepcb.stm32 import fast_finish as fast
from smilepcb.stm32.bank_finish import BOARD, LEDGER, MARKER


@pytest.mark.parametrize("failure", [
    None, "skip", "late", "timeout", "warning", "erc", "gap", "usb", "matrix", "layer",
    "bank-rejected", "wrong-stage", BOARD, LEDGER, MARKER,
])
def test_one_final_gate_or_original_bytes(tmp_path, monkeypatch, failure):
    exercise_finish(tmp_path, monkeypatch, failure, no_bank=failure in (BOARD, LEDGER, MARKER))


@pytest.mark.parametrize("failure", [None, "gap", "warning", "erc", "usb", "timeout"])
def test_inapplicable_bank_still_requires_full_verification(tmp_path, monkeypatch, failure):
    exercise_finish(tmp_path, monkeypatch, failure, no_bank=True)


@pytest.mark.parametrize("failure", [None, "final-reject", "warning", "gap"])
def test_exposed_corner_tail_is_rechecked_before_verification(tmp_path, monkeypatch, failure):
    exercise_finish(tmp_path, monkeypatch, failure, no_bank=True, exposed=True)


def exercise_finish(tmp_path, monkeypatch, failure, *, no_bank, exposed=False):
    project = tmp_path / "input"
    project.mkdir()
    files = (BOARD, LEDGER, MARKER)
    for name in files:
        (project / name).write_bytes(b"input")
    sequence = []
    last_stage = b"final_tails" if exposed else b"corners"
    entry = dict(pad_group_gaps=0, copper_layers=2, usb_lengths_mm={"D+": 6.5},
                 matrix_field_preserved=True, all_pin_nets_match=True,
                 all_key_and_led_centres_match=True)

    def stage(path, folder, kind, **kwargs):
        assert path.parent != project
        sequence.append(kind)
        if kind == "bank" and failure == "bank-rejected":
            return dict(accepted=False, reason="No intact lateral corridor")
        if kind == "bank" and no_bank:
            if failure in files:
                (path.parent / failure).write_bytes(b"unexpected change")
            return dict(accepted=False, outcome="no_candidate")
        if kind == "corners" and failure == "wrong-stage":
            return dict(accepted=False, outcome="no_candidate")
        for name in files:
            (path.parent / name).write_bytes(kind.encode())
        if failure == "timeout" and kind == "corners":
            raise TimeoutError("no time")
        if exposed and kind == "corners":
            return dict(accepted=True, dangling_endpoints=["stub"])
        if kind == "final_tails":
            return dict(accepted=failure != "final-reject")
        return {"accepted": failure != "skip"}

    def verify(path):
        sequence.append("verify")
        assert path.read_bytes() == last_stage
        return dict(entry, **{
            "gap": dict(pad_group_gaps=1), "layer": dict(copper_layers=4),
            "matrix": dict(matrix_field_preserved=False), "usb": dict(usb_lengths_mm={}),
        }.get(failure, {}))

    def rules(path, *args, **kwargs):
        sequence.append("rules")
        assert (path / BOARD).read_bytes() == last_stage
        clean = {k: dict(exit_code=0, severity={}, schematic_parity=0, unconnected_items=0)
                 for k in ("erc", "drc")}
        if failure == "warning":
            clean["drc"]["severity"] = {"warning": 1}
        if failure == "erc":
            clean["erc"]["severity"] = {"error": 1}
        return clean

    monkeypatch.setattr(fast, "run_stage", stage)
    monkeypatch.setattr(fast, "rule_checks", rules)
    result = fast.attempt(project, tmp_path, entry, reflow=True, verify=verify,
                          deadline=time.perf_counter() + (1 if failure == "late" else 600),
                          protected=[])
    if not failure:
        expected = ["tails", "bank", "corners"] + (["final_tails"] if exposed else [])
        assert sequence == expected + ["verify", "rules"]
        assert result["accepted"]
        assert result["stages"]["bank"]["accepted"] is not no_bank
    else:
        assert not result["accepted"]
        if failure in files or failure == "bank-rejected":
            assert sequence == ["tails", "bank"]
    assert all((project / n).read_bytes() == (b"input" if failure else last_stage)
               for n in files)


def test_endpoint_scan_uses_native_centreline_and_excludes_vias():
    class Item:
        def __init__(self, uid, kind="PCB_TRACK"):
            self.m_Uuid = self
            self.uid = uid
            self.kind = kind

        def GetClass(self):
            return self.kind

        def AsString(self):
            return self.uid

    class Board:
        ready = False

        def BuildConnectivity(self):
            self.ready = True

        def GetTracks(self):
            return [Item("via", "PCB_VIA"), Item("stub"), Item("pad")]

        def GetConnectivity(self):
            return self

        def TestTrackEndpointDangling(self, item, ignore_in_pad):
            assert self.ready and ignore_in_pad and item.kind == "PCB_TRACK"
            return item.uid == "stub"

    assert fast.dangling_ids(Board()) == ["stub"]
