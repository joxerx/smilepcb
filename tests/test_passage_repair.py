from smilepcb.keyboard_routing.joint_repair import (
    CutHistory, shared_blocker_trials, straight_joins, trial_schedule,
)


def track(a, b, **options):
    return {'class': 'PCB_TRACK', 'locked': False, 'net': 'N', 'layer': 0,
            'width': 2, 'start': a, 'end': b, **options}


def test_straight_join_requires_same_line_construction_and_empty_joint():
    tracks = {'a': track((1, 1), (2, 2)), 'b': track((3, 3), (2, 2))}
    assert straight_joins(tracks, tracks, lambda *args: True) == [('a', 'b')]
    assert not straight_joins(tracks, tracks, lambda *args: False)
    for edit in ({'net': 'B'}, {'locked': True}, {'class': 'PCB_VIA'}, {'width': 1},
                 {'layer': 31}, {'start': (3, 2)}, {'start': (0, 0)}):
        edited = {**tracks, 'b': {**tracks['b'], **edit}}
        assert not straight_joins(edited, edited, lambda *args: True)
    tracks['branch'] = track((2, 2), (2, 3))
    assert not straight_joins(tracks, tracks, lambda *args: True)


def test_common_cut_never_grows_through_missing_or_protected_segment():
    a = dict(removed={'a'}, soft={'a', 'b', 'c'}, target_pads={'s'}, cost=1)
    b = dict(removed={'c'}, soft={'a', 'b', 'c'}, target_pads={'t'}, cost=1)
    joins = [('a', 'b'), ('b', 'c')]
    assert not shared_blocker_trials([[a], [b]], joins=joins)
    a['removed'].add('b')
    assert shared_blocker_trials([[a], [b]], joins=joins) == [
        ((a, b), {'a', 'b', 'c'}, {'a', 'b', 'c'})]
    b['soft'].remove('a')
    assert not shared_blocker_trials([[a], [b]], joins=joins)


def test_confirmed_failures_reorder_without_eliminating_fallbacks():
    tracks = {'a': {'net': 'X'}, 'b': {'net': 'Y'}}
    memory = CutHistory(tracks)
    plans = [{'removed': {uid}, 'id': i} for i, uid in enumerate('aab')]
    queue = trial_schedule(plans, lambda *_: [], history=memory)
    assert next(queue)[0]['id'] == 0
    failed = dict(stage='restore', steps=[dict(net='X', accepted=False)], removed_ids=['a','b'])
    assert not memory.observe(dict(failed, stage='proof'))
    assert not memory.observe(dict(failed, feedback_removed_ids=['a','b','c']))
    assert memory.observe(failed)
    assert memory.penalty({'b'}) == CutHistory(tracks).penalty({'a'}) == 0
    assert [plan['id'] for plan, _, _ in queue] == [2, 1, 2, 0, 1]
