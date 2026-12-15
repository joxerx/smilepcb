"""Reconstruct shared turns from matching straight runs on both sides of a bend."""
from collections import defaultdict
from dataclasses import dataclass
from math import sqrt
from statistics import median

from .bank_extension import lane
from .bundle_geometry import paths_clear
from .polish_geometry import shape_score


@dataclass(frozen=True)
class Span:
    index: int
    axis: int
    reverse: bool
    points: tuple
    first: int
    last: int
    mirror: int = 1

    @property
    def y(self):
        return self.points[self.first][1]

    @property
    def shift(self):
        return self.points[self.last][1]-self.y

    def bend_key(self, chains):
        """Stable across sliding, path reversal and new segment identities."""
        c = chains[self.index]
        low, high = sorted((self.y, self.y+self.shift))
        return c['net'], c['layer'], self.axis, low, high

    def apply(self, turn):
        pts = self.points
        bend = lane(pts[self.first], 1, turn, self.shift, pts[self.last][0], 0)
        path = [*pts[:self.first], *bend, *pts[self.last+1:]]
        if self.mirror == -1:
            path = [(-x, y) for x, y in path]
        if self.axis:
            path = [(y, x) for x, y in path]
        return path[::-1] if self.reverse else path


def _spans(chain, index, mirror=1):
    width = chain['width']
    for axis in (0, 1):
        coords = tuple((mirror*q[axis], q[1-axis]) for q in chain['path'])
        for reverse in (False, True):
            pts = coords[::-1] if reverse else coords
            rails = [i for i, (a, b) in enumerate(zip(pts, pts[1:]))
                     if b[0]-a[0] >= 5*width and a[1] == b[1]]
            for i, j in zip(rails, rails[1:]):
                span = Span(index, axis, reverse, pts, i, j+1, mirror)
                if abs(span.shift) < 3*width:
                    continue
                # Only monotone links between two parallel runs. Keep excursions
                # around obstacles and branches outside this operation.
                if all(b[0] >= a[0] and (b[1]-a[1])*span.shift >= 0
                       for a, b in zip(pts[i+1:j], pts[i+2:j+1])):
                    yield span


def groups(chains, *, pairs=False, mirror=1):
    """Group by entry pitch. The second pass permits different exit offsets."""
    if pairs and mirror == 1:
        yield from groups(chains, pairs=True, mirror=-1)
    minimum = 2 if pairs else 3
    buckets = defaultdict(list)
    for index, chain in enumerate(chains):
        for s in _spans(chain, index, mirror):
            buckets[chain['layer'], chain['width'], chain['role'], s.axis, (s.shift > 0 if pairs else s.shift)].append(s)
    for (_, width, _, _, _), spans in sorted(buckets.items()):
        group = []
        nets = set()
        for s in sorted(spans, key=lambda a: (a.y, a.points, a.first)):
            net = chains[s.index]['net']
            if group:
                pitch = s.y - group[-1].y
                near = abs(s.points[s.first+1][0]-group[-1].points[group[-1].first+1][0])
                if (net in nets or not width < pitch <= 5*width or near > abs(s.shift)+pitch
                        or len(group) > 1 and pitch != group[1].y-group[0].y):
                    if len(group) >= minimum:
                        yield group
                    group, nets = [], set()
            group.append(s)
            nets.add(net)
        if len(group) >= minimum:
            yield group


def proposals(group, chains, gap):
    """Slide one shared diagonal with constant pitch measured normal to copper."""
    shift = group[0].shift
    pitch = group[1].y-group[0].y
    width = chains[group[0].index]['width']
    if pitch < width+gap:
        return
    offsets = [round((s.y-group[0].y)*(sqrt(2)-1)) * (1 if shift < 0 else -1)
               for s in group]
    starts = [s.points[s.first+1][0]-d for s, d in zip(group, offsets)]
    ends = [s.points[s.last-1][0]-abs(s.shift)-d for s, d in zip(group, offsets)]
    if max(starts+ends)-min(starts+ends) <= 2:
        return
    mid = round(median(starts+ends))
    turns = {mid+round(k*pitch/4) for k in range(-8, 9)} | set(starts+ends)
    for turn in sorted(turns, key=lambda t: (abs(t-mid), t)):
        if any(turn+d-s.points[s.first][0] < width*2 or
               s.points[s.last][0]-turn-d-abs(s.shift) < width*2
               for s, d in zip(group, offsets)):
            continue
        paths = [s.apply(turn+d) for s, d in zip(group, offsets)]
        if any(shape_score(path, 0) > shape_score(s.points, 0)+1
               for path, s in zip(paths, group)):
            continue
        if paths_clear(paths, [width]*len(paths), gap):
            yield paths


def stable_runs(rows):
    """Preserve the interior of equally spaced lanes during single-net edits."""
    buckets = defaultdict(list)
    for t in rows.values():
        for axis in (0, 1):
            a, b = t['start'], t['end']
            if a[1-axis] == b[1-axis]:
                low, high = sorted((a[axis], b[axis]))
                if high-low >= 8*t['width']:
                    buckets[t['layer'], t['width'], axis].append(
                        (a[1-axis], low, high, t['net']))
    locks = defaultdict(set)
    for (layer, w, axis), lanes in buckets.items():
        lanes.sort()
        for i, a in enumerate(lanes):
            for j in range(i+1, len(lanes)):
                b = lanes[j]
                pitch = b[0]-a[0]
                if pitch > 5*w:
                    break
                if pitch <= w or a[3] == b[3]:
                    continue
                for c in lanes[j+1:]:
                    if c[0] > b[0]+pitch+2:
                        break
                    if abs(c[0]-b[0]-pitch) > 2 or c[3] in (a[3], b[3]):
                        continue
                    lo, hi = max(a[1],b[1],c[1]), min(a[2],b[2],c[2])
                    if hi-lo >= 8*w:
                        for y, _, _, net in (a,b,c):
                            locks[net,layer].add((axis,y,lo+2*w,hi-2*w))

    def keeps(net, layer, path, old=None):
        def folded():
            # A hairpin can get undeserved credit for going back along the bus.
            # Only shorten a folded run if its continuing arm stays on axis.
            if not old:
                return False
            for a,b,c in zip(old,old[1:],old[2:]):
                if sum((a[i]-b[i])*(c[i]-b[i]) for i in (0,1)) <= 0:
                    continue
                if y in (a[1-axis], b[1-axis], c[1-axis]):
                    return any(p[1-axis] == q[1-axis] == y
                               and min(max(p[axis],q[axis]),hi) > max(min(p[axis],q[axis]),lo)
                               for p,q in zip(path,path[1:]))
            return False

        def covers(points):
            return any(a[1-axis] == b[1-axis] == y and min(a[axis],b[axis]) <= lo
                       and max(a[axis],b[axis]) >= hi for a,b in zip(points,points[1:]))
        for axis, y, lo, hi in locks[net,layer]:
            if (old is None or covers(old)) and not covers(path) and not folded():
                return False
        return True
    return keeps
