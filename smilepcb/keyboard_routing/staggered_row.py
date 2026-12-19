"""Join tilted row contacts in physical order, leaving long aligned runs intact."""
import math
import time


def span_budget(a, b):
    """Allow one normal link budget per MX pitch across a staggered gap."""
    pitches = math.dist(a, b) / 19_050_000
    return min(10.0, 3.0 * max(1.0, pitches))


def link_row(board, net, pads, *, row_layer, deadline, axes=None):
    from .local_router import xy
    from .grid_search import valid_plan
    from .cluster_axes import LinkFrame
    from .matrix import KeyboardRouter
    from .native_graph import copper_graph
    from .row_clusters import _link_metrics
    from smilepcb.native_worker import snapshot
    if len(pads) < 2 or not all(pad.IsOnLayer(row_layer) for pad in pads):
        return None
    from .cluster_axes import common_angle, in_order, local_link
    axes = axes or {}
    def cluster(pad):
        return axes.get(pad.m_Uuid.AsString())
    pads = in_order(pads, lambda pad: xy(pad.GetPosition()), cluster if axes else None, 0)
    frame_pads = {}
    before = snapshot(board)['tracks']
    router = KeyboardRouter(board, deadline=deadline, compact=True,
                            track_width_nm=board.GetDesignSettings().m_TrackMinWidth or 150000)
    router.grid_step = 250000
    router.connection_budget_s = 2
    router.heuristic_weight = 3
    links = []
    accepted = False
    try:
        from .cluster_rows import row_plans
        lanes = row_plans(router, pads, cluster, row_layer, net, min(deadline,time.monotonic()+1.5)) if axes else {}
        for i, (left, right) in enumerate(zip(pads, pads[1:])):
            # Keep the overall field deadline even on a reversed retry.
            span = span_budget(xy(left.GetPosition()), xy(right.GetPosition()))
            router.search_budget_s = span
            router.deadline = min(deadline, time.monotonic()+span)
            if router.expired():
                return None
            link_end = router.deadline
            mark = len(router.added)
            router.grid_only = True
            angle = common_angle(cluster(left), cluster(right))
            linked = False
            if angle:
                # Reserve part of the same allowance for the original search.
                router.deadline = min(deadline, time.monotonic()+span*.65)
                if i in lanes:
                    if not valid_plan(router, [(row_layer,path) for path in lanes[i]], [], net):
                        return None
                    for path in lanes[i]:
                        router.add_path(path, row_layer, net)
                    linked = True
                else:
                    linked = local_link(router, xy(left.GetPosition()), xy(right.GetPosition()), angle, row_layer, net)
                router.deadline = min(deadline, link_end)
                if linked:
                    for uid in router.added[mark:]:
                        frame_pads[uid] = [left.m_Uuid.AsString(), right.m_Uuid.AsString()]
            elif i-1 in lanes and i+1 in lanes:
                # The two tilted spans can share a short board-axis transition.
                # Only use a future landing when its tap is committed as well.
                a, b = lanes[i-1][-1][-1], lanes[i+1][0][-1]
                for bridge in LinkFrame(a, b, 0).candidates(False):
                    if router.expired():
                        break
                    if valid_plan(router, [(row_layer,bridge)], [], net):
                        router.add_path(bridge, row_layer, net)
                        linked = True
                        break
            if not linked and not router.connect(left, right):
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
                    links=links, frame_pads=frame_pads, trunk_ids=[], access_ids=[], link_ids=added, object_ids=added,
                    trunk_paths=[], inline_vias=0, routed_branches=0)
    finally:
        if not accepted:
            for item in list(board.GetTracks()):
                if item.m_Uuid.AsString() not in before:
                    board.Delete(item)
            board.BuildConnectivity()
