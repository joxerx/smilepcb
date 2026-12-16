"""Opt-in finishing transaction. Only the final saved copy can be promoted."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from smilepcb.keyboard_firmware import file_hashes
from smilepcb.keyboard_routing import generated_provenance as provenance
from smilepcb.lab_tools import rule_checks, worker
from smilepcb.routing_checks import require_clean_rules
from smilepcb.stm32 import bank_finish
from smilepcb.stm32.bank_finish import dangling_ids


def native_tails(request):
    """Peel dangling branches on one in-memory board, preserving all pad groups."""
    from smilepcb.native_worker import p, snapshot
    from smilepcb.keyboard_routing import field_contract as field
    from smilepcb.keyboard_routing.cleanup import cleanup_generated, prune_reported_tails
    from smilepcb.keyboard_routing.generation import generation_profile
    from smilepcb.keyboard_routing.reported_tail_contract import (
        interface_source_ids, require_exact_tail_delta, retire_prerequisites,
    )
    path = Path(request["board"])
    deadline = time.monotonic() + request["budget_s"]
    contract = field.load(path.parent)
    if not contract or contract.get("scope") != "matrix-with-controller":
        raise ValueError("A complete matrix receipt is required")
    owned = set(request["owned"])
    hard = set(request["protected"]) | interface_source_ids(path.parent)
    with generation_profile("dsn-process-v2"):
        board = p.LoadBoard(str(path))
        field.verify_native(board, contract, deadline=deadline)
        rounds = []
        while True:
            if time.monotonic() >= deadline:
                raise TimeoutError("Endpoint cleanup timed out")
            ids = dangling_ids(board)
            if not ids:
                break
            if len(rounds) >= 8 or set(ids) & contract["tracks"].keys():
                raise ValueError("Use full diagnosis for a matrix stub or a long cascade")
            # Use the same ownership gate as CLI-reported tails. These records
            # describe native endpoint queries, not a substitute DRC report.
            findings = [dict(type="track_dangling", severity="warning",
                             source="native-endpoint", items=[dict(uuid=uid)]) for uid in ids]
            updated = retire_prerequisites(contract, findings, generated_ids=owned,
                                           protected_ids=hard)
            before = snapshot(board)
            immutable = (hard | (before["tracks"].keys() - owned)
                         | updated["tracks"].keys() | updated["prerequisite_tracks"].keys())
            immutable &= before["tracks"].keys()
            prune_reported_tails(board, findings, protected=immutable,
                                 budget_s=min(30, deadline - time.monotonic()))
            require_exact_tail_delta(before, snapshot(board), ids)
            cascade = cleanup_generated(board, protected=immutable, deadline=deadline)
            field.verify_native(board, updated, deadline=deadline)
            rounds.append(dict(endpoints=ids, cascade=cascade["removed_ids"]))
            contract = updated
        if rounds:
            field.publish(board, path, contract, deadline=deadline)
    return dict(accepted=True, rounds=rounds)


def run_stage(path, folder, kind, *, protected, deadline):
    """Each native stage checks its own field and copper ownership on the trial."""
    start = time.perf_counter()
    before = provenance.inventory(path)
    request = dict(board=str(path), protected=protected, owned=provenance.generated_ids(path),
                   tidy=kind == "corners", check_endpoints=kind == "corners")
    timeout = min(90, deadline - time.perf_counter())
    if timeout <= 4:
        raise TimeoutError("No time for " + kind)
    request["budget_s"] = timeout - 4
    script = __file__ if kind in ("tails", "final_tails") else bank_finish.__file__
    status = worker(Path(script), request, folder / (kind + ".log"), timeout_s=timeout)
    if status.get("accepted") is True:
        provenance.record_creation(path, before, creator={
            "tails": "native-endpoint-cleanup", "bank": "lateral-bank-reflow",
            "corners": "corner-cleanup",
            "final_tails": "native-endpoint-cleanup",
        }[kind])
    status["elapsed_s"] = time.perf_counter() - start
    return status


def attempt(project, out, independent, *, reflow, verify, deadline, protected):
    """Keep the original untouched on rejection, including its ledger and field."""
    start = time.perf_counter()
    stages = {}
    if deadline - start < 120 or independent["pad_group_gaps"] or independent["copper_layers"] != 2:
        return dict(accepted=False, reason="Insufficient budget or unconnected source")
    folder = out / "fast-finish"
    trial = folder / "project"
    shutil.copytree(project, trial)
    path = trial / bank_finish.BOARD
    try:
        for kind in (("tails", "bank", "corners") if reflow else ("tails", "corners")):
            if kind == "bank":
                before_bank = file_hashes(trial)
            status = run_stage(path, folder, kind, protected=protected, deadline=deadline)
            stages[kind] = status
            # Only an unmodified, inapplicable bank pass can be skipped.
            # Corners and the final independent checks are still mandatory.
            if (kind == "bank" and status.get("accepted") is False
                    and status.get("outcome") == "no_candidate"):
                if file_hashes(trial) != before_bank:
                    raise ValueError("Bank changed the trial without a candidate")
                continue
            if status.get("accepted") is not True:
                raise ValueError(kind + ": " + status.get("reason", "rejected"))
        # A shortcut can expose a former branch. Re-scan the saved board
        # with updated ownership rather than deleting the reported IDs.
        if stages["corners"].get("dangling_endpoints"):
            status = run_stage(path, folder, "final_tails", protected=protected, deadline=deadline)
            stages["final_tails"] = status
            if status.get("accepted") is not True:
                raise ValueError("Post-corner endpoint cleanup rejected")
        candidate = verify(path)
        bank_finish.require_preserved(candidate, independent)
        tick = time.perf_counter()
        checks = rule_checks(trial, folder / "checks", "keyboard", timeout_s=240, deadline=deadline)
        require_clean_rules(checks)
        checked_s = time.perf_counter() - tick
        bank_finish.promote(project, trial, deadline)
    except (ValueError, RuntimeError, TimeoutError, subprocess.TimeoutExpired) as exc:
        return dict(accepted=False, reason=str(exc)[:800], stages=stages,
                    elapsed_s=time.perf_counter() - start)
    return dict(accepted=True, independent=candidate, checks=checks, stages=stages,
                checks_s=checked_s, elapsed_s=time.perf_counter() - start)


if __name__ == "__main__":
    print(json.dumps(native_tails(json.load(sys.stdin))))
