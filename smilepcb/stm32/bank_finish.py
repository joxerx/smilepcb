"""Optional, isolated right/left bank polish after the complete-board proof."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from smilepcb.keyboard_routing.field_contract import MARKER, validate
from smilepcb.keyboard_routing.generated_provenance import MARKER as LEDGER
from smilepcb.keyboard_routing.joint_repair_contract import replace_field

BOARD = "keyboard.kicad_pcb"


def change_bank(before, after, field, *, columns, auxiliary, owned, protected, exits):
    """Replace accesses only. Rebind displaced generated ground leads after refill."""
    validate(before, field)
    if field.get("scope") != "matrix-with-controller" or field.get("generation_profile") != "dsn-process-v2":
        raise ValueError("Bank recovery requires a complete ordered matrix")
    old, new = before["tracks"], after["tracks"]
    removed, added = old.keys() - new.keys(), new.keys() - old.keys()
    if not removed or not added or not removed <= set(owned) or removed & set(protected):
        raise ValueError("Missing ownership or protected copper in bank change")
    matrix = {v[1] for v in field["terminals"].values() if v[0] == "columns"}
    if not columns or not columns <= matrix:
        raise ValueError("Invalid column group")
    lost = {old[u]["net"] for u in removed}
    revived = {new[u]["net"] for u in added}
    if not columns <= lost or lost != revived or not lost <= columns | {"GND"} | auxiliary:
        raise ValueError("Bank change lost or introduced an unrelated signal")
    for u in removed & field["roles"].keys():
        if field["roles"][u] != "column_access" or old[u]["net"] not in columns:
            raise ValueError("Field trunks and other banks must stay fixed")
    revised = deepcopy(field)
    pre = revised["prerequisite_tracks"]
    for u in removed & pre.keys():
        if old[u]["net"] != "GND":
            raise ValueError("Only generated ground returns can be relocated")
        del pre[u]
    roles = {u: "column_access" for u in added if new[u]["net"] in columns}
    result = replace_field(before, after, revised, removed=removed, generated_ids=owned,
                           protected_ids=protected, new_roles=roles)
    result["retired_source_ids"] = sorted(set(field.get("retired_source_ids", ())) | (removed & exits))
    validate(after, result)
    return result


def dangling_ids(board):
    """Query KiCad's connectivity index, ignoring tracks within pads."""
    board.BuildConnectivity()
    graph = board.GetConnectivity()
    return sorted(t.m_Uuid.AsString() for t in board.GetTracks()
                  if t.GetClass() == "PCB_TRACK" and graph.TestTrackEndpointDangling(t, True))


def native(request):
    from smilepcb.native_worker import p, snapshot
    from smilepcb.keyboard_routing.bank_reflow import NoReflowCandidate, reflow_copy
    from smilepcb.keyboard_routing.field_contract import load, verify_native
    from smilepcb.keyboard_routing.interface_contract import load_interfaces, load_verified_interfaces
    from smilepcb.keyboard_routing.generation import generation_profile
    src = Path(request["board"])
    root = src.parent
    cfg = json.loads((root / ".smilepcb-keyboard.json").read_text())
    field = load(root)
    if not field or field.get("scope") != "matrix-with-controller":
        return {"accepted": False, "reason": "No complete matrix handoff"}
    deadline = time.monotonic() + request["budget_s"]
    with generation_profile("dsn-process-v2"):
        entry = p.LoadBoard(str(src))
        verify_native(entry, field, deadline=deadline)
        live = load_verified_interfaces(entry, cfg, root, deadline=deadline, retire_completed=True)
        if not live:
            return {"accepted": False, "reason": "No recorded controller launches"}
        original = load_interfaces(root)
        dst = root.parent / "proposed.kicad_pcb"
        if request.get('tidy'):
            from smilepcb.keyboard_routing.corner_native import refine
            before = snapshot(entry)
            protected = set(request['protected']) | set(live['source_tracks'])
            owned = set(request['owned'])
            report, removed, roles = refine(entry, field, cfg=cfg, owned=owned,
                                             protected=protected, deadline=deadline)
            if not removed:
                return dict(accepted=False, reason='No safe shortcuts', **report)
            if not removed <= owned or not p.SaveBoard(str(dst), entry):
                raise ValueError('Unowned removal or failed shortcut save')
        else:
            try:
                report = reflow_copy(src, dst, timeout_s=deadline - time.monotonic())
            except NoReflowCandidate as exc:
                return dict(accepted=False, outcome="no_candidate", reason=str(exc))
        proposed = p.LoadBoard(str(dst))
        if request.get('tidy'):
            updated = replace_field(before, snapshot(proposed), field, removed=removed,
                                    generated_ids=owned, protected_ids=protected, new_roles=roles,
                                    row_transitions=report.get('row_transitions', ()))
            updated['retired_source_ids'] = sorted(set(field.get('retired_source_ids', ())) |
                                                   (removed & original['tracks'].keys()))
        else:
            updated = change_bank(snapshot(entry), snapshot(proposed), field,
                columns=set(report["order"]), auxiliary=set(live.get("local_closed_nets", ())),
                owned=request["owned"], protected=set(request["protected"]) | set(live["source_tracks"]),
                exits=set(original["tracks"]))
        verify_native(proposed, updated, deadline=deadline)
        load_verified_interfaces(proposed, cfg, root, deadline=deadline, retire_completed=True)
        if proposed.GetConnectivity().GetUnconnectedCount(False):
            raise ValueError("Disconnected bank after save")
        if request.get("check_endpoints"):
            report["dangling_endpoints"] = dangling_ids(proposed)
        (root / MARKER).write_text(json.dumps(updated, indent=2) + "\n")
        dst.replace(src)
        return {"accepted": True, **report}


def promote(project, trial, deadline):
    """Promote all three files together, restoring the accepted board on failure."""
    names = (MARKER, LEDGER, BOARD)
    original = {name: (project / name).read_bytes() for name in names}
    try:
        for name in names:
            if time.perf_counter() >= deadline:
                raise TimeoutError("Bank promotion exceeded the build budget")
            (trial / name).replace(project / name)
    except BaseException:
        for name, data in original.items():
            (project / name).write_bytes(data)
        raise


def require_preserved(candidate, independent):
    if (candidate["pad_group_gaps"] or candidate["copper_layers"] != 2
            or not candidate["matrix_field_preserved"] or not candidate["all_pin_nets_match"]
            or not candidate["all_key_and_led_centres_match"]
            or candidate["usb_lengths_mm"] != independent["usb_lengths_mm"]):
        raise ValueError("Bank verification failed")


def finish(project, out, independent, checks, *, protected, deadline, verify, tidy=False):
    from smilepcb.lab_tools import worker, rule_checks
    from smilepcb.routing_checks import require_clean_rules
    from smilepcb.keyboard_routing.generated_provenance import inventory, generated_ids, record_creation
    require_clean_rules(checks)
    if independent["pad_group_gaps"] or independent["copper_layers"] != 2:
        raise ValueError("Expected connected two-layer source")
    started = time.perf_counter()
    if deadline - started < 60:
        return independent, checks, {"accepted": False, "reason": "Insufficient time to qualify a copy"}
    folder = out / ("corner-cleanup" if tidy else "bank-reflow")
    trial = folder / "project"
    shutil.copytree(project, trial)
    path = trial / BOARD
    before = inventory(path)
    owned = generated_ids(path)
    try:
        timeout = min(90, deadline - time.perf_counter())
        status = worker(Path(__file__), dict(board=str(path), budget_s=timeout-4, protected=protected,
                        owned=owned, tidy=tidy), folder / "native.log", timeout_s=timeout)
        if status["accepted"] is not True:
            return independent, checks, status
        record_creation(path, before, creator="corner-cleanup" if tidy else "lateral-bank-reflow")
        candidate = verify(path)
        require_preserved(candidate, independent)
        actual = rule_checks(trial, folder / "checks", "keyboard", timeout_s=240, deadline=deadline)
        require_clean_rules(actual)
        # The approved entry is also the before-view for this exact cold run.
        shutil.copyfile(project / BOARD, folder / "before.kicad_pcb")
        promote(project, trial, deadline)
    except (ValueError, RuntimeError, TimeoutError, subprocess.TimeoutExpired) as exc:
        return independent, checks, {"accepted": False, "reason": str(exc)[:800]}
    status["elapsed_s"] = time.perf_counter() - started
    return candidate, actual, status


if __name__ == "__main__":
    print(json.dumps(native(json.load(sys.stdin))))
