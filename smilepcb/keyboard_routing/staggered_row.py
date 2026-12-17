"""Join tilted row contacts in physical order, leaving long aligned runs intact."""
import math
import time


def span_budget(a, b):
    """Allow one normal link budget per MX pitch across a staggered gap."""
    pitches = math.dist(a, b) / 19_050_000
    return min(10.0, 3.0 * max(1.0, pitches))


def link_row(board, net, pads, *, row_layer, deadline):
    from .local_router import xy
    from .matrix import KeyboardRouter
    from .native_graph import copper_graph
    from .row_clusters import _link_metrics
    from smilepcb.native_worker import snapshot
    if len(pads) < 2 or not all(pad.IsOnLayer(row_layer) for pad in pads):
        return None
    pads = sorted(pads, key=lambda pad: xy(pad.GetPosition()))
    before = snapshot(board)['tracks']
    router = KeyboardRouter(board, deadline=deadline, compact=True,
                            track_width_nm=board.GetDesignSettings().m_TrackMinWidth or 150000)
    router.grid_step = 250000
    router.connection_budget_s = 2
    router.heuristic_weight = 3
    links = []
    accepted = False
    try:
        for i, (left, right) in enumerate(zip(pads, pads[1:])):
            # Keep the overall field deadline even on a reversed retry.
            span = span_budget(xy(left.GetPosition()), xy(right.GetPosition()))
            router.search_budget_s = span
            router.deadline = min(deadline, time.monotonic()+span)
            if router.expired():
                return None
            mark = len(router.added)
            router.grid_only = True
            if not router.connect(left, right):
                router.deadline = min(deadline, time.monotonic()+span)
                if not router.connect(right, left):
                    return None
            links.append({'from_spine': i, 'to_spine': i+1, 'complete': True,
                          'object_ids': router.added[mark:]})
        graph = copper_graph(board, {net}, deadline, include_zones=False)
        ids = {n['item'].m_Uuid.AsString(): i for i,n in enumerate(graph['nodes'])}
        if len({graph['find'](ids[d.m_Uuid.AsString()]) for d in pads}) != 1:
            return None
        tracks = snapshot(board)['tracks']
        added = sorted(set(tracks)-set(before))
        if set(added) != set(router.added) or any(tracks.get(u)!=v for u,v in before.items()):
            raise ValueError('Row chain modified prior copper')
        for link in links:
            link.update(_link_metrics({uid: tracks[uid] for uid in link['object_ids']}))
        accepted = True
        return dict(net=net, complete=True, topology='staggered_chain', pad_count=len(pads),
                    links=links, trunk_ids=[], access_ids=[], link_ids=added, object_ids=added,
                    trunk_paths=[], inline_vias=0, routed_branches=0)
    finally:
        if not accepted:
            for item in list(board.GetTracks()):
                if item.m_Uuid.AsString() not in before:
                    board.Delete(item)
            board.BuildConnectivity()
