"""Shorten complete, generated inter-LED chains through two-pad channels."""
from collections import defaultdict
from math import dist
import time


def templates(a, b, windows, width, clearance):
    """Sweep the legal gap in half widths. Mirror the chamfers on reversed rows."""
    height = abs(b[1] - a[1])
    if not width or not 0 < height <= b[0] - a[0]:
        return
    sign = 1 if b[1] > a[1] else -1
    margin = clearance + (width + 1) // 2
    for lo, hi, y in windows:
        if not (a[0] < lo < hi < b[0] and min(a[1], b[1]) < y < max(a[1], b[1])):
            continue
        mid = (lo + hi) // 2
        for i in range(1 + (hi - lo - 2*margin)//width):
            step = i*width//2
            for x in sorted({mid-step, mid+step}):
                cut = min(height//6, (x-a[0])//2, (b[0]-x)//2)
                if cut < width or min(x-lo, hi-x) < margin:
                    continue
                yield [a, (x-cut, a[1]), (x, a[1]+sign*cut), (x, b[1]-sign*cut),
                       (x+cut, b[1]), b]


def simple_chain(parts, start, end, layers):
    """Require a single open chain, with no branches, orphans or width changes."""
    adj = defaultdict(list)
    widths = set()
    length = hops = 0
    for t in parts:
        if t['locked']:
            return
        a, b = tuple(t['start']), tuple(t['end'])
        if t['class'] == 'PCB_VIA':
            u, v = (layers[0], a), (layers[1], a)
            hops += 1
        elif t['class'] == 'PCB_TRACK' and a != b:
            u, v = (t['layer'], a), (t['layer'], b)
            widths.add(t['width'])
            length += dist(a,b)
        else:
            return
        adj[u].append(v)
        adj[v].append(u)
    if (hops < 2 or len(widths) != 1 or len(adj[start]) != 1 or len(adj[end]) != 1
            or len(adj) != len(parts)+1 or any(len(z)>2 for z in adj.values())):
        return
    todo, seen = [start], set()
    while todo:
        node = todo.pop()
        seen.add(node)
        todo.extend(q for q in adj[node] if q not in seen)
    if end in seen and len(seen) == len(adj):
        return widths.pop(), length, hops


def connect(board, tracks, allowed, deferred, deadline):
    from smilepcb.native_worker import p
    from .local_router import LocalRouter, xy
    from .grid_search import valid_plan

    if board.GetCopperLayerCount()!=2:
        return []
    slots, ends, nets = defaultdict(list), defaultdict(list), defaultdict(dict)
    for fp in board.GetFootprints():
        pads = list(fp.Pads())
        face = fp.GetLayer()
        for q in pads:
            ends[q.GetNetname()].append((fp.GetReference(),face,xy(q.GetPosition())))
        if len(pads) != 2 or not fp.GetReference().startswith('C'):
            continue
        left,right = sorted(pads, key=lambda q:xy(q.GetPosition()))
        if left.GetPosition().y == right.GetPosition().y and all(q.IsOnLayer(face) for q in pads):
            slots[face].append((left.GetBoundingBox().GetRight(), right.GetBoundingBox().GetLeft(),
                                left.GetPosition().y))
    if not slots:
        return []
    for uid,t in tracks.items():
        nets[t['net']][uid] = t
    layers = (p.F_Cu, p.B_Cu)
    plans = []
    # Keep old foreign chains as conservative blockers. Index each replacement
    # immediately so two candidate signals cannot claim the same opening.
    routers = {}
    for net, terminals in sorted(ends.items()):
        if time.monotonic() >= deadline:
            break
        if not net.startswith('RGB_') or len(terminals)!=2 or not nets[net].keys() <= allowed:
            continue
        (name,face,a),(other,side,b) = sorted(terminals,key=lambda t:t[2])
        if (face!=side or name==other or not all(n.startswith('LED') for n in (name,other))
                or face not in slots):
            continue
        info = simple_chain(list(nets[net].values()), (face,a), (face,b), layers)
        if not info:
            continue
        width, old, vias = info
        if width not in routers:
            routers[width] = LocalRouter(board,compact=True,track_width_nm=width,
                                         deferred_zone_ids=deferred,deadline=deadline)
        router = routers[width]
        gap = max(router.minimum_clearance,router.net_clearances.get(net,0))
        if not router._candidate_source_refresh(net):
            break
        for path in templates(a,b,sorted(slots[face]),width,gap):
            length = sum(map(dist,path,path[1:]))
            if length >= old or not valid_plan(router,[(face,path)],[],net):
                continue
            if time.monotonic() >= deadline:
                break
            first = len(router.added)
            router.add_path(path,face,net)
            if len(routers)>1:
                fresh = set(router.added[first:])
                for t in board.GetTracks():
                    if t.m_Uuid.AsString() in fresh:
                        for index in routers.values():
                            if index is not router:
                                index.index(t)
            plans.append(dict(net=net,layer=board.GetLayerName(face),path=path,
                              via_saving=vias,length_saving_nm=round(old-length)))
            break
    if plans:
        retired = {u for move in plans for u in nets[move['net']]}
        for t in list(board.GetTracks()):
            if t.m_Uuid.AsString() in retired:
                board.Delete(t)
    return plans
