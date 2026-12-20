from time import monotonic

from smilepcb.keyboard_routing import feeder_budget
from smilepcb.stm32.generate import _deferred_request, _placement_passes


def test_scout_requires_failed_batch_and_multiple_distinct_nets():
    pending = {'a': 1, 'b': 1}
    failed = {'accepted': False}
    with feeder_budget.planning(True, scout_until=monotonic()+60):
        assert feeder_budget.defer_repair(pending, failed)
        assert not feeder_budget.defer_repair({'a': 2}, failed)
        assert not feeder_budget.defer_repair(pending, None)
        assert not feeder_budget.defer_repair(pending, {'accepted': True})
        with feeder_budget.planning(True, scout_until=monotonic()-1):
            assert not feeder_budget.defer_repair(pending, failed)
        assert feeder_budget.defer_repair(pending, failed)
    assert not feeder_budget.defer_repair(pending, failed)
    with feeder_budget.planning(False, scout_until=monotonic()+60):
        assert not feeder_budget.defer_repair(pending, failed)


def test_replay_is_bounded_and_independent_of_later_exclusions():
    req = dict(scout_seconds=360, budget_s=600, excluded_core_poses=[[3, 5, 0]])
    result = dict(status='access-rejected', ordered_controller=dict(matrix=dict(
        repair_scope='deferred_multi_feeder_repair', pending_matrix={'a': 2, 'b': 1})))
    gaps, replay = _deferred_request(req, result, 80.4)
    req['excluded_core_poses'].append([1, 2, 90])
    assert gaps == 3 and replay['budget_s'] == 519
    assert replay['excluded_core_poses'] == [[3, 5, 0]]
    assert not replay['has_next_pose'] and not _deferred_request(replay, result, 12)
    assert not _deferred_request(req, result, 381)
    assert not _deferred_request(req, dict(result, status='placed'), 15)


def test_fresh_poses_before_recovery_then_minimum_remaining_gaps():
    queue = []
    passes = _placement_passes(3, queue)
    assert next(passes) == (0, None)
    queue.append((5, 0, 'a'))
    assert next(passes) == (1, None)
    queue.append((2, 1, 'b'))
    assert list(passes) == [(2, None), (1, 'b'), (0, 'a')]
