"""One detour may protect a reopened group, never exempt it from recovery."""
from types import SimpleNamespace
import sys

import pytest

from smilepcb.keyboard_routing import feeder_repair as repair


def test_only_cut_geometry_of_three_or_more_reopened_neighbours_is_reserved():
    tracks = {name: {'net': name[0]} for name in ('a1', 'a2', 'b1', 'c1', 'd1')}
    pending = {'open': 1}
    after = {'a': 1, 'b': 1, 'c': 1}
    assert repair._bypass_witness(pending, after, tracks, tracks) == ['a1', 'a2', 'b1', 'c1']
    assert not repair._bypass_witness(pending, after, ['a1', 'a2', 'b1'], tracks)
    assert not repair._bypass_witness(pending, {**after, **pending}, tracks, tracks)
    assert not repair._bypass_witness({'open': 2}, after, tracks, tracks)


@pytest.mark.parametrize('success', [True, False])
def test_one_exact_detour_then_restore_the_original_domain(monkeypatch, success):
    calls = []
    clock = SimpleNamespace(now=0.)
    monkeypatch.setattr(repair, 'time', SimpleNamespace(monotonic=lambda: clock.now))
    def solve(board, nets, protected, *, deadline, probe_bypass=False, bypass=False, **kw):
        calls.append((protected, deadline, probe_bypass, bypass))
        if probe_bypass:
            clock.now += 20
            return [dict(accepted=False, bypass_ids=['u', 'v', 'w'])]
        if bypass:
            clock.now = deadline
            return [dict(accepted=success)]
        assert deadline - clock.now >= repair._REPAIR_WINDOW_S
        return [dict(accepted=True)]
    monkeypatch.setattr(repair, '_repair_feeders', solve)
    initial = {'immutable'}
    rows = repair._first_wave(None, {'test'}, initial, allow_bypass=True, deadline=180)
    assert calls[:2] == [(initial, 180, True, False),
                         (initial | {'u', 'v', 'w'}, 20 + repair._REPAIR_WINDOW_S, False, True)]
    assert calls[2:] == ([] if success else [(initial, 180, False, False)])
    assert initial == {'immutable'} and rows[-1]['accepted']


@pytest.mark.parametrize('allowed, budget', [(True, 150), (False, 500)])
def test_no_probe_for_small_budget_or_group_only(monkeypatch, allowed, budget):
    calls = []
    monkeypatch.setattr(repair, 'time', SimpleNamespace(monotonic=lambda: 0.))
    def repair_once(board, nets, protected, **kw):
        calls.append(kw)
        return []
    monkeypatch.setattr(repair, '_repair_feeders', repair_once)
    assert not repair._first_wave(None, set(), set(), allow_bypass=allowed, deadline=budget)
    assert calls == [dict(deadline=budget)]


def test_coarse_probe_gives_way_to_full_fine_search_and_native_proof(monkeypatch):
    from test_participant_restore_clock import supply_board
    probes = []
    def route(board, router, nets, **options):
        probes.append((router.grid_step, getattr(router, 'search_expansion_limit', None)))
        return 1  # Deliberately premature success on the coarse grid.
    def partitions(*args):
        return [{'a', 'b'}] if len(probes) == 2 else [{'a'}, {'b'}]
    monkeypatch.setattr(repair, 'time', SimpleNamespace(monotonic=lambda: 0.))
    monkeypatch.setitem(sys.modules, 'smilepcb.keyboard_routing.completion', SimpleNamespace(pad_partitions=partitions))
    monkeypatch.setitem(sys.modules, 'smilepcb.keyboard_routing.native_graph', SimpleNamespace(route_components=route))
    rows, _ = repair._restore_participant_partitions(
        supply_board(), [{'a', 'b'}], {'supply'}, {'a':'supply', 'b':'supply'}, set(),
        lambda board, **kw: SimpleNamespace(**kw, added=[]), deadline=60, quick_coarse=True)
    assert probes == [(500000, 2000), (125000, None)]
    assert rows[-1]['partition_proof_checked'] and rows[-1]['restored']
