"""Check every edit against a fresh native index, including rejected joins."""
import sys
from unittest.mock import patch

from smilepcb.native_worker import p, snapshot
from smilepcb.keyboard_routing import local_router
from smilepcb.keyboard_routing.cleanup import normalize_shallow_branches
from smilepcb.keyboard_routing.generation import generation_profile
from smilepcb.keyboard_routing.interface_launches import reserve_launches


def point(x, y):
    return p.VECTOR2I(p.FromMM(x), p.FromMM(y))


def fixture():
    b = p.BOARD()
    b.SetCopperLayerCount(2)
    settings = b.GetDesignSettings()
    settings.m_MinClearance = 150_000
    settings.m_TrackMinWidth = 150_000
    for name in ('bus', 'led', 'launch'):
        b.Add(p.NETINFO_ITEM(b, name))
    corners = [(0, 0), (26, 0), (26, 24), (0, 24)]
    for a, z in zip(corners, corners[1:] + corners[:1]):
        edge = p.PCB_SHAPE(b)
        edge.SetShape(p.SHAPE_T_SEGMENT)
        edge.SetLayer(p.Edge_Cuts)
        edge.SetStart(point(*a))
        edge.SetEnd(point(*z))
        edge.SetWidth(50_000)
        b.Add(edge)

    def wire(net, face, a, z, width=150_000):
        t = p.PCB_TRACK(b)
        t.SetStart(point(*a))
        t.SetEnd(point(*z))
        t.SetLayer(face)
        t.SetWidth(width)
        t.SetNet(b.FindNet(net))
        b.Add(t)
        return t.m_Uuid.AsString()

    work = set()
    for y, face, net in ((2, p.F_Cu, 'bus'), (7, p.B_Cu, 'led'), (12, p.F_Cu, 'bus')):
        width = 200_000 if y == 7 else 150_000
        wire(net, face, (2, y), (5, y), width)
        work.add(wire(net, face, (2, y), (7, y + 2), width))
    # Block both 45-degree alternatives on the last branch.
    wire('led', p.F_Cu, (3, 13), (3, 14))
    wire('led', p.F_Cu, (6, 12.5), (6, 13))
    uid = wire('launch', p.F_Cu, (12, 19), (17, 19))
    port = dict(net='launch', added_ids=[uid], pad_ids=[], kind='same_layer',
                terminal_id=uid, exit_layer=p.F_Cu, exit_nm=(17_000_000, 19_000_000),
                heading_origin_nm=(12_000_000, 19_000_000))
    return b, work, port


def obstacles(router):
    return {(layer, cell): sorted((uid, net, gap) for uid, _, net, gap in bucket)
            for layer, cells in router.buckets.items() for cell, bucket in cells.items()}


def exercise(mode):
    b, work, port = fixture()
    if mode == 'paired':
        # These two editable arms are each other's only original witness.
        # Removing the first must keep the second out of the remaining work.
        work = set()
        for y in (16, 17):
            t = p.PCB_TRACK(b)
            t.SetStart(point(2, 15))
            t.SetEnd(point(8, y))
            t.SetLayer(p.B_Cu)
            t.SetNet(b.FindNet('bus'))
            t.SetWidth(150_000)
            b.Add(t)
            work.add(t.m_Uuid.AsString())
    if mode == 'single':
        work = {t.m_Uuid.AsString() for t in b.GetTracks()
                if t.GetLayer() == p.B_Cu and t.m_Uuid.AsString() in work}
    if mode == 'zone':
        zone = p.ZONE(b)
        zone.SetIsRuleArea(True)
        zone.SetLayer(p.B_Cu)
        zone.Outline().NewOutline()
        for xy in ((20, 1), (21, 1), (21, 3), (20, 3)):
            zone.Outline().Append(point(*xy))
        b.Add(zone)
    before = snapshot(b)['tracks']
    regular = local_router.LocalRouter
    starts = []
    views = []

    class Checked(regular):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            starts.append(self)

        def with_live_segments(self, segments, **kwargs):
            fixed = obstacles(self)
            branch = super().with_live_segments(segments, **kwargs)
            assert fixed == obstacles(self)
            visible = set(branch._quality_tracks)
            missing = {t.m_Uuid.AsString() for t in b.GetTracks()} - visible
            assert len(missing) == 1 and missing <= work
            fresh = regular(b, ignored_copper=missing)
            assert obstacles(branch) == obstacles(fresh)
            assert branch.net_clearances == fresh.net_clearances
            assert branch._quality_tracks == fresh._quality_tracks
            views.append(missing)
            return branch

    with reserve_launches([port] if mode in ('active', 'held', 'resolved') else [],
                          resolved=[()] if mode != 'active' else [],
                          repair_reserved=[()] if mode == 'held' else []):
        with patch.object(local_router, 'LocalRouter', Checked):
            report = normalize_shallow_branches(b, editable_ids=work if mode != 'empty' else [])
    if mode == 'empty':
        assert not starts and not views and not report['changes']
        return
    if mode in ('paired', 'single'):
        assert report['changes'] == 1 and len(starts) == 1
        assert len(views) == int(mode == 'paired')
        return
    assert report['changes'] == 2, report
    if mode in ('held', 'active', 'zone'):
        assert len(starts) == 3 and not views
    else:
        assert len(starts) == 1 and len(views) == 3
    after = snapshot(b)['tracks']
    assert all(after[k] == before[k] for k in before.keys() - set(report['removed_ids']))
    assert len(report['added_ids']) == 2
    assert all(abs(after[k]['end'][0] - after[k]['start'][0]) ==
               abs(after[k]['end'][1] - after[k]['start'][1]) for k in report['added_ids'])


with generation_profile('dsn-process-v2'):
    for case in sys.argv[1:]:
        exercise(case)
