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

    @property
    def y(self):
        return self.points[self.first][1]

    @property
    def shift(self):
        return self.points[self.last][1]-self.y

    def apply(self, turn):
        pts = self.points
        bend = lane(pts[self.first], 1, turn, self.shift, pts[self.last][0], 0)
        path = [*pts[:self.first], *bend, *pts[self.last+1:]]
        if self.axis:
            path = [(y, x) for x, y in path]
        return path[::-1] if self.reverse else path


def _spans(chain, index):
    width = chain['width']
    for axis in (0, 1):
        coords = tuple((q[axis], q[1-axis]) for q in chain['path'])
        for reverse in (False, True):
            pts = coords[::-1] if reverse else coords
            rails = [i for i, (a, b) in enumerate(zip(pts, pts[1:]))
                     if b[0]-a[0] >= 5*width and a[1] == b[1]]
            for i, j in zip(rails, rails[1:]):
                span = Span(index, axis, reverse, pts, i, j+1)
                if abs(span.shift) < 3*width:
                    continue
                # Only monotone links between two parallel runs. Keep excursions
                # around obstacles and branches outside this operation.
                if all(b[0] >= a[0] and (b[1]-a[1])*span.shift >= 0
                       for a, b in zip(pts[i+1:j], pts[i+2:j+1])):
                    yield span


def groups(chains):
    """Find equally spaced adjacent lanes that make the same lateral shift."""
    buckets = defaultdict(list)
    for index, chain in enumerate(chains):
        for s in _spans(chain, index):
            buckets[chain['layer'], chain['width'], chain['role'], s.axis, s.shift].append(s)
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
                    if len(group) >= 3:
                        yield group
                    group, nets = [], set()
            group.append(s)
            nets.add(net)
        if len(group) >= 3:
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
    ends = [s.points[s.last-1][0]-abs(shift)-d for s, d in zip(group, offsets)]
    if max(starts+ends)-min(starts+ends) <= 2:
        return
    mid = round(median(starts+ends))
    turns = {mid+round(k*pitch/4) for k in range(-8, 9)} | set(starts+ends)
    for turn in sorted(turns, key=lambda t: (abs(t-mid), t)):
        if any(turn+d-s.points[s.first][0] < width*2 or
               s.points[s.last][0]-turn-d-abs(shift) < width*2
               for s, d in zip(group, offsets)):
            continue
        paths = [s.apply(turn+d) for s, d in zip(group, offsets)]
        if any(shape_score(path, 0) > shape_score(s.points, 0)+1
               for path, s in zip(paths, group)):
            continue
        if paths_clear(paths, [width]*len(paths), gap):
            yield paths
