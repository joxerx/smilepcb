"""Verify physical gates and transactional rollback at the first fill."""
import pytest

from smilepcb.stm32 import route
from test_generated_provenance import U, G, N, write_board


def proof(**missing):
    return dict(pad_group_gaps=sum(missing.values()), pad_groups_missing=missing,
                matrix_field_preserved=True, all_pin_nets_match=True,
                all_key_and_led_centres_match=True, copper_layers=2)


@pytest.mark.parametrize("reason", [
    "closed", "timeout", "split", "unsafe", "moved", "no-zone",
    "stale", "pad-change", "crossed", "foreign", "reopened",
])
def test_trial_supply_on_disposable_board(tmp_path, reason):
    project = tmp_path / "source"
    project.mkdir()
    board = project / "keyboard.kicad_pcb"
    write_board(board, [U, G], net="rail")
    field = project / ".smilepcb-field.json"
    ledger = project / ".smilepcb-generated.json"
    field.write_text("field")
    ledger.write_text("ledger")
    orig = {path.name: path.read_bytes() for path in project.iterdir()}
    events = []

    def call(op, name, *, board_override, **kw):
        events.append(op)
        assert board_override != board
        assert orig == {path.name: path.read_bytes() for path in project.iterdir()}
        if op == "planes":
            write_board(board_override, [U, G], net="rail", zones=reason != "no-zone")
        elif op == "stitch":
            if reason == "timeout":
                raise TimeoutError()
        elif op == "complete":
            assert kw['protected_ids'] == [U] and kw['strategy'] == 'signal_negotiate'
            write_board(board_override, [U, N], net="rail", zones=True,
                        moved=[U] if reason == "moved" else [])
            (board_override.parent / ledger.name).write_text("new ledger")
            (board_override.parent / field.name).write_text("new field")
            return dict(accepted=True, pad_group_gaps=0, matrix_field_preserved=True,
                        old_pad_partitions_preserved=reason != "unsafe",
                        removed_source_ids=[U if reason == "crossed" else G])
        elif op == "verify" and name == "trial-filled":
            if reason == "foreign":
                return proof(signal=1)
            return proof(rail=1, ret=1) if reason == "split" else proof(rail=1)
        else:
            assert op == "verify" and name == "trial-saved"
            out = proof(ret=1) if reason == "reopened" else proof()
            out['matrix_field_preserved'] = reason != "stale"
            out['all_pin_nets_match'] = reason != "pad-change"
            return out

    result = route.try_supply_fill(project, tmp_path, proof(rail=1, ret=9), call,
                                   planes=['ret'], power=['rail'], protected=[U])
    if reason == "closed":
        assert events == ['planes', 'stitch', 'verify', 'complete', 'verify']
        assert result == proof() and route.has_zones(board)
        assert set(route.inventory(board)) == {U, N}
        assert field.read_text() == "new field" and ledger.read_text() == "new ledger"
    else:
        assert result is None
        assert orig == {path.name: path.read_bytes() for path in project.iterdir()}


@pytest.mark.parametrize("missing", [
    {}, dict(p=1), dict(ret=1), dict(p=2, ret=7), dict(other=1, ret=1),
    dict(p=1, ret=1, other=1), dict(p=1, ret=0),
])
def test_unrelated_cases_never_launch_workers(tmp_path, missing):
    def unexpected(*a, **kw):
        pytest.fail("unnecessary trial")

    assert route.try_supply_fill(tmp_path, tmp_path, proof(**missing), unexpected,
                                 planes=['ret'], power=['p'], protected=[]) is None
