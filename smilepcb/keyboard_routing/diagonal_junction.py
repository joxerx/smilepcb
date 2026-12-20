"""Identify common diagonals and extend an outer lane to a movable via."""
from collections import defaultdict
from math import dist, sqrt

from .corner_cleanup import _bevel_remaining, alternatives
from .follow_geometry import direction
from .via_junction_geometry import arm_options
from .parallel_neighbors import frame
from .polish_geometry import octile, valid_shape
from .route_cohesion import MM, RUN, family


def guides(index):
    """For each outer lane remember its two neighbours and their common span."""
    result = defaultdict(set)
    for r in index.runs:
        a, b = r['start'], r['end']
        if a[0] == b[0] or a[1] == b[1] or dist(a, b) < RUN:
            continue
        d, mid, _, _ = frame(a, b)
        left, right = [], []
        for (net, offset, width), spans in index.index.neighbor_intervals(
                a, b, r['layer'], r['net'], r['width']).items():
            for lo, hi in spans:
                if hi-lo >= RUN:
                    side = left if offset < mid else right
                    side.append((net, offset, width, lo, hi))
        for low in left:
            for high in right:
                start, end = max(low[3], high[3]), min(low[4], high[4])
                if low[0] == high[0] or end-start < RUN:
                    continue
                layer = r['layer']
                result[r['net'],layer,d,round(mid*sqrt(2))].add((start,end,None))
                for outer, other in ((low,high), (high,low)):
                    # Reflect the opposite lane. Equal copper gaps also work
                    # when the power rail and signal have different widths.
                    sign = 1 if outer[1] > mid else -1
                    target = 2*mid-other[1]+sign*(outer[2]-other[2])/2
                    result[outer[0],layer,d,round(outer[1]*sqrt(2))].add(
                        (start,end,round(target*sqrt(2))))
    return result


def shared_segments(guides, chain):
    for a,b in zip(chain['path'],chain['path'][1:]):
        if not (a[0] != b[0] and abs(a[0]-b[0]) == abs(a[1]-b[1])):
            continue
        d,_,lo,hi = frame(a,b)
        key = chain['net'],chain['layer'],d,a[1]-d[1]*a[0]
        for x,y,target in guides.get(key, ()):
            if min(hi,y) > max(lo,x):
                yield d,x,y,target


def _returns(back, site, width):
    """Keep the incoming carrier or simplify around obstacles on its face."""
    path = [*back[:-1], site]
    squares = {(b, direction(b,a), direction(b,c))
               for a,b,c in zip(path,path[1:],path[2:])
               if (a[0]-b[0])*(c[0]-b[0]) + (a[1]-b[1])*(c[1]-b[1]) == 0}
    choices = {tuple(q) for q in arm_options(back,site)}
    choices.add(_bevel_remaining(path,width,squares))
    if squares:
        choices.update(map(tuple, alternatives(path,width)))
    for q in sorted(choices, key=lambda a: (len(a),a)):
        if valid_shape(q) and min(map(dist,q,q[1:])) >= width:
            yield q


def _length(arms):
    return sum(dist(a,b) for q in arms for a,b in zip(q,q[1:]))


def proposals(star, rails):
    """Extend the opposite approach on its existing line. No new dogleg."""
    if len(star['arms']) != 2 or family(star['net']) not in ('rgb','power'):
        return
    origin = star['origin']
    for i,arm in enumerate(star['arms']):
        other = star['arms'][1-i]
        old, back = arm['path'], other['path']
        if len(old) < 4 or arm['layer'] == other['layer']:
            continue
        if any(shared_segments(rails,other)):
            continue
        ux,uy = direction(back[-2],origin)
        if max(abs(ux),abs(uy)) != 1:
            continue
        spans = list(shared_segments(rails,arm))
        for d,_,_,target in spans:
            if target is None:
                continue
            sign = d[1]
            det = uy-sign*ux
            if not det:
                continue
            delta = round((target-(origin[1]-sign*origin[0]))/det)
            site = origin[0]+delta*ux, origin[1]+delta*uy
            if not delta or dist(site,origin) > RUN:
                continue
            if direction(back[-2],site) != (ux,uy) or dist(back[-2],site) < other['width']:
                continue
            for path in octile(old[0], site):
                if not valid_shape(path) or len(path) >= len(old):
                    continue
                if any(dist(a,b) < arm['width'] for a,b in zip(path,path[1:])):
                    continue
                ray,_,lo,hi = frame(*path[-2:])
                if ray != d or any(axis != d or x < lo-1 or y > hi+1 or
                                   c is None or abs(c-target)>1 for axis,x,y,c in spans):
                    continue
                for approach in _returns(back,site,other['width']):
                    paths = [path, list(approach)]
                    if i:
                        paths.reverse()
                    extra = _length(paths)-_length((old,back))
                    if extra <= MM/2 and sum(map(len,paths)) < len(old)+len(back):
                        yield (sum(map(len,paths)), extra, dist(origin,site), site, paths)
