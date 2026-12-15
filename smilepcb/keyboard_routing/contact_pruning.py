"""Remove redundant generated copper without moving a retained centreline."""
from collections import defaultdict
from heapq import heappop, heappush
from math import dist


def _side(a, b, q):
    return (b[0]-a[0])*(q[1]-a[1]) - (b[1]-a[1])*(q[0]-a[0])


def _box(a, b):
    return min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])


def _touch(a, b, extra=0):
    return all(a[i] <= b[i+2]+extra and b[i] <= a[i+2]+extra for i in (0, 1))


def _partition(lines):
    """Split only in memory. Never round a non-integral intersection onto copper."""
    cuts = {u: {a, b} for u, (a, b) in lines.items()}
    crossings = set()
    boxes = {u: _box(a, b) for u, (a, b) in lines.items()}
    order = sorted(lines, key=boxes.get)
    for i, u in enumerate(order):
        a, b = lines[u]
        for v in order[i+1:]:
            if boxes[v][0] > boxes[u][2]:
                break
            if not _touch(boxes[u], boxes[v]):
                continue
            c, d = lines[v]
            p, q = _side(a,b,c), _side(a,b,d)
            r, s = _side(c,d,a), _side(c,d,b)
            if p*q > 0 or r*s > 0:
                continue
            if p*q < 0 and r*s < 0:
                nums = [b[k]*r-a[k]*s for k in (0,1)]
                if any(n % (r-s) for n in nums):
                    return {}, set()
                pt = tuple(n//(r-s) for n in nums)
                crossings.add(pt)
                cuts[u].add(pt)
                cuts[v].add(pt)
            else:
                for t, pt, side in ((u,c,p), (u,d,q), (v,a,r), (v,b,s)):
                    if not side and _touch(boxes[t], _box(pt,pt)):
                        cuts[t].add(pt)
    return cuts, crossings


def _edge(a,b):
    return (a,b) if a < b else (b,a)


def _bypass(adj, start, end, skip, widths, width, limit):
    """Require a short, still present, same-layer path at least as wide."""
    queue = [(0, start)]
    seen = set()
    while queue:
        cost, a = heappop(queue)
        if a in seen:
            continue
        if a == end:
            return True
        seen.add(a)
        for b in adj[a]:
            edge = _edge(a,b)
            length = cost+dist(a,b)
            if b not in seen and edge not in skip and length <= limit and widths[edge] >= width:
                heappush(queue, (length,b))
    return False


def _plan(tracks, movable, anchors):
    lines = {u: (tuple(t['start']), tuple(t['end'])) for u,t in tracks.items()}
    cuts, crossings = _partition(lines)
    if not cuts:
        return {}
    parts, owners = {}, defaultdict(list)
    for u, (a,b) in lines.items():
        path = sorted(cuts[u], reverse=a>b)
        parts[u] = list(zip(path,path[1:]))
        for s,t in parts[u]:
            owners[_edge(s,t)].append(u)
    lost = defaultdict(set)
    widths, editable = {}, {}
    adj = defaultdict(set)
    for edge, ids in owners.items():
        a,b = edge
        adj[a].add(b)
        adj[b].add(a)
        # Keep the widest conductor. Among equals prefer fixed and then longer.
        best = min(ids, key=lambda u: (-tracks[u]['width'], u in movable,
                                      -dist(*lines[u]), _edge(*lines[u]), u))
        widths[edge] = tracks[best]['width']
        for u in ids:
            if u in movable and u != best:
                lost[u].add(edge)
        if all(u in movable for u in ids):
            editable[edge] = best

    # Only small returns through a proper crossing. Retain all terminals,
    # branches and intentional rings that have no crossing.
    for origin in sorted(crossings):
        if len(adj[origin]) < 4:
            continue
        choices = []
        for first in sorted(adj[origin]):
            path = [origin, first]
            while len(adj[path[-1]]) == 2:
                path.append(next(iter(adj[path[-1]]-{path[-2]})))
            if path[-1] == origin or len(adj[path[-1]]) < 3:
                continue
            edges = [_edge(a,b) for a,b in zip(path,path[1:])]
            width = max(widths[e] for e in edges)
            length = sum(dist(*e) for e in edges)
            if length > 16*width or not all(e in editable for e in edges):
                continue
            if any(_touch(_box(*e), box, width//2) for e in edges for box in anchors):
                continue
            bent = any(_side(a,b,c) for a,b,c in zip(path,path[1:],path[2:]))
            if not bent and all(_edge(origin,b) in editable for b in adj[origin]):
                continue
            if _bypass(adj, origin, path[-1], set(edges), widths, width, min(20*width, 3*length)):
                choices.append((not bent, -length, edges))
        if choices:
            for a,b in min(choices)[2]:
                adj[a].remove(b)
                adj[b].remove(a)
                lost[editable[a,b]].add((a,b))

    changes = {}
    for u, missing in lost.items():
        keep = []
        for a,b in parts[u]:
            if _edge(a,b) not in missing:
                if keep and keep[-1][1] == a:
                    keep[-1] = keep[-1][0], b
                else:
                    keep.append((a,b))
        changes[u] = keep
    return changes


def prune_contacts(tracks, movable, anchors=()):
    """Map original segment IDs to surviving subsegments in original direction."""
    per_plane = defaultdict(dict)
    for u,t in tracks.items():
        if t['start'] != t['end'] and t['net']:
            per_plane[t['net'],t['layer']][u] = t
    changes = {}
    for key, rows in per_plane.items():
        if rows.keys() & movable:
            changes.update(_plan(rows, movable, dict(anchors).get(key, ())))
    return changes
