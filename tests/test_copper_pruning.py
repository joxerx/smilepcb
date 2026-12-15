"""Synthetic subgraphs, all dimensions in nm."""
from smilepcb.keyboard_routing import contact_pruning, shared_turns


def track(a, b, net="A", layer=0, width=150000):
    return dict(net=net, layer=layer, width=width, start=a, end=b)


def prune(tracks, movable, anchors=()):
    return contact_pruning.prune_contacts(tracks, movable, anchors)


def test_return_stops_at_first_contact_in_the_middle_of_an_immutable_rail():
    traces = dict(rail=track((-4000000, 0), (4000000, 0)),
                  stem=track((0, -1800000), (2200000, 400000)),
                  hook=track((2200000, 400000), (2200000, 0)))
    assert prune(traces, {'stem', 'hook'}) == {
        'stem': [((0, -1800000), (1800000, 0))], 'hook': []}
    for change in (dict(net="B"), dict(layer=31)):
        assert not prune(dict(traces, rail=dict(traces['rail'], **change)), {'stem', 'hook'})
    assert not prune(traces, {'stem'})
    assert not prune(traces, {'stem','hook'}, {('A', 0): [(2090000, 290000, 2290000, 490000)]})


def test_retains_a_branch_and_both_open_ends_on_a_crossed_triangle():
    traces = dict(through=track((-2500000, 0), (3000000, 0)),
                  a=track((-2000000, 1000000), (-500000, -500000)),
                  b=track((-500000, -500000), (1000000, 1000000)))
    assert prune(traces, set(traces)) == {
        'a': [((-2000000, 1000000), (-1000000, 0))],
        'b': [((0, 0), (1000000, 1000000))]}
    assert not prune(dict(traces, branch=track((-500000,-500000),(-500000,-3000000))), set(traces))


def test_keep_wider_fixed_copper_and_exposed_remainder():
    t=dict(rail=track((0,0),(3000000,0),width=250000),
           return_leg=track((5000000,0),(1000000,0)),
           tap=track((2000000,0),(2000000,1200000)))
    assert prune(t, {'return_leg'}) == {'return_leg': [((5000000,0),(3000000,0))]}
    assert not prune(t, {'rail'})
    assert not prune(t, set())


def test_nested_same_width_track_reduces_to_single_unbroken_run():
    t=dict(long=track((0,0),(6000000,6000000)), short=track((0,0),(4000000,4000000)))
    assert prune(t, set(t)) == {'short': []}


def test_parallel_run_survives_individual_simplification():
    rows = {str(i):track((0, i*500000), (7500000, i*500000), net=str(i))
            for i in range(3)}
    guard = shared_turns.stable_runs(rows)
    assert guard('2', 0, [(0, 1000000), (6500000, 1000000), (7500000, 2000000)]) is False
    assert guard('2', 0, [(0, 1000000), (7500000, 1000000), (8000000, 1500000)])
    assert guard('2', 31, [(0, 1000000), (7500000, 500000)])


def test_foldback_can_be_removed_if_remaining_rail_stays_on_axis():
    rows = {str(i):track((0, i*500000), (7500000, i*500000), net=str(i))
            for i in range(3)}
    guard = shared_turns.stable_runs(rows)
    old = [(3000000,1500000),(500000,1500000),(0,1000000),(7500000,1000000)]
    direct = [old[0],(3500000,1000000),old[-1]]
    assert guard('2',0,direct,old)
    assert not guard('2',0,[(3000000,1500000),(3600000,900000),(7400000,900000),old[-1]],old)


def test_allow_removing_an_acute_return_one_step_before_the_straight():
    rows = {str(i):track((0, i*500000), (7500000, i*500000), net=str(i))
            for i in range(3)}
    old = [(3000000,1500000),(-500000,1500000),(0,1000000),(7500000,1000000)]
    direct = [old[0],(3500000,1000000),old[-1]]
    assert shared_turns.stable_runs(rows)('2',0,direct,old)
