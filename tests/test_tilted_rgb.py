"""Tilted LED paths can borrow an axis across a short fixed-end window."""
from math import atan2, degrees, remainder

import pytest

from smilepcb.key_pose import turn
from smilepcb.keyboard_routing.tilted_bundles import Guide, MM, PARALLEL, relation
from smilepcb.keyboard_routing.tilted_rgb import _approaches, _exact_path, rgb_continuations


def sample(angle, *, row=False, wrong_frame=False, different_face=False):
    a = (40 * MM, 40 * MM)
    b = tuple(round(q + d) for q, d in zip(a, turn(16 * MM, 0, angle)))
    y = (a[1] + b[1]) // 2 + 2 * MM
    rgb = [(38 * MM, y - MM), (40 * MM, y), (54 * MM, y), (54 * MM, y - MM)]
    tracks = {
        str(i): {'net': 'data', 'layer': 2, 'start': p, 'end': q, 'width': 150_000, 'class': 'PCB_TRACK'}
        for i, (p, q) in enumerate(zip(rgb, rgb[1:]))
    }
    tracks['rail'] = dict(net='row' if row else 'other-data', layer=0 if different_face else 2,
                          start=a, end=b)
    chain = dict(net='data', layer=2, width=150_000, path=rgb, ids=['0', '1', '2'])
    footprints = {
        str(i): dict(ref=f'SW{i}', position=p, rotation=0 if wrong_frame else -angle)
        for i, p in enumerate(((37 * MM, 42 * MM), (56 * MM, 42 * MM)), 1)
    }
    return dict(footprints=footprints), tracks, [chain], {'rail'}


@pytest.mark.parametrize('angle', [3.7, -7, 11.25, -12.5])
@pytest.mark.parametrize('row', [False, True])
def test_local_miters_and_fixed_ends(angle, row):
    field, tracks, chains, carriers = sample(angle, row=row)
    options = list(rgb_continuations(field, tracks, chains, carriers, expired=lambda: False))
    assert 0 < len(options) <= 96
    assert any(len(move['path']) == 4 for _, (move,), *_ in options)
    for _, (move,), guide, _, _ in options:
        assert move['new'][0] == move['path'][0]
        assert move['new'][-1] == move['path'][-1]
        assert move['rgb_carrier'] == 'rail'
        for a, b in zip(move['new'], move['new'][1:]):
            heading = degrees(atan2(b[1] - a[1], b[0] - a[0]))
            assert min(abs(remainder(heading, 45)), abs(remainder(heading - angle, 45))) < .01
        assert any(c >= PARALLEL and run >= 7 * MM for c, run, _
                   in (relation(guide.a, guide.b, p, q) for p, q in zip(move['new'], move['new'][1:])))


@pytest.mark.parametrize('ineligible', ['wrong_frame', 'different_face'])
def test_incumbent_without_local_frame_stays_fixed(ineligible):
    args = sample(-7, **{ineligible: True})
    assert not list(rgb_continuations(*args, expired=lambda: False))


def test_expired_worklist_yields_no_changes():
    assert not list(rgb_continuations(*sample(-7), expired=lambda: True))


def test_preserves_existing_wider_parallel_group():
    from smilepcb.keyboard_routing.tilted_bundles import preserves_pairs

    parallel = ('retained', (0, 0), (12 * MM, 0))
    move = dict(net='data', path=[(0, 2 * MM), (12 * MM, 2 * MM)],
                new=[(0, 2 * MM), (6 * MM, 2 * MM)])
    assert preserves_pairs([move], [parallel])
    assert not preserves_pairs([move], [parallel], keep_long=True)


def test_arbitrary_incumbent_ray_is_not_extended():
    ref = Guide('guide', 2, (0, 0), (12 * MM, 0))
    assert _approaches((0, 0), (MM, MM // 2), ref, MM, 1) == [(MM, MM)]


@pytest.mark.parametrize('bad_ids', [['1', '0', '2'], ['0', '1', 'bogus'], ['0', '1', '1', '2'],
                                    ['0', '1']])
def test_bad_chain_segment_order_is_rejected(bad_ids):
    field, tracks, (chain,), carriers = sample(-7)
    chain['ids'] = bad_ids
    assert not list(rgb_continuations(field, tracks, [chain], carriers, expired=lambda: False))


def test_degenerate_chain_is_rejected():
    field, tracks, chains, carriers = sample(-7)
    tracks['1']['end'] = tracks['1']['start']
    assert not list(rgb_continuations(field, tracks, chains, carriers, expired=lambda: False))


def test_exact_path_keeps_native_collinear_edge_boundary():
    _, tracks, (chain,), _ = sample(-7)
    a, b = tracks['1']['start'], tracks['1']['end']
    middle = ((a[0] + b[0]) // 2, a[1])
    tracks['middle'] = dict(tracks['1'], start=middle)
    tracks['1']['end'] = middle
    chain['ids'].insert(2, 'middle')
    assert _exact_path(chain, tracks) == [*chain['path'][:2], middle, *chain['path'][2:]]


def test_slide_long_existing_entry_instead_of_inserting_short_dogleg():
    # An eight millimetre straight can reach the new guide by extending
    # another millimetre. The cap applies to movement of the existing bend.
    guide = Guide('guide', 2, (0, 0), (12 * MM, 3 * MM))
    origin, elbow = (0, 0), (8 * MM, 0)
    _, normal = guide.frame()
    lane = normal[0] * 9 * MM
    assert (9 * MM, 0) in _approaches(origin, elbow, guide, lane, 1)
    assert (11 * MM, 0) not in _approaches(origin, elbow, guide, normal[0] * 11 * MM, 1)
