"""Plan in the axes of a connected KLE group, collide in real board coordinates."""
from dataclasses import dataclass
import math

from smilepcb.key_pose import turn
from .field_geometry import column_paths, preferred_paths

# KLE placement, footprint rotation and the inverse transform each round to nm.
ROUNDING_NM = 5


@dataclass(frozen=True)
class Cluster:
    first_key: int
    angle: float


def cluster_axes(keys):
    """Connect nearby parallel key envelopes, independent of KLE pivot and net."""
    if not any(key.get('angle_deg') for key in keys):
        return {}
    groups = {}
    pending = {key['id']: key for key in keys}
    while pending:
        start = min(pending)
        first = pending.pop(start)
        angle = first.get('angle_deg', 0)
        cluster = Cluster(start, angle)
        queue = [first]
        while queue:
            key = queue.pop()
            groups[key['id']] = cluster
            x, y = key['center_mm']
            w, h = key['size_u']
            for i, peer in list(pending.items()):
                if abs(math.remainder(peer.get('angle_deg', 0) - angle, 360)) > 1e-6:
                    continue
                u, v = peer['center_mm']
                dx, dy = turn(u-x, v-y, -angle)
                pw, ph = peer['size_u']
                gap_x = max(0, abs(dx)/19.05 - (w+pw)/2)
                gap_y = max(0, abs(dy)/19.05 - (h+ph)/2)
                if math.hypot(gap_x, gap_y) <= 1:
                    queue.append(pending.pop(i))
    return groups


def common_angle(a, b):
    return a.angle if a is not None and a == b else 0


def in_order(items, point, cluster, axis):
    """Sort within each physical run. Keep distinct halves in board order."""
    ordered = sorted(items, key=lambda x: (point(x)[axis], point(x)[1-axis]))
    if not cluster:
        return ordered
    from itertools import groupby
    result = []
    for group, run in groupby(ordered, cluster):
        if group and group.angle:
            run = sorted(run, key=lambda x: turn(*point(x), -group.angle)[axis])
        result.extend(run)
    return result


class LinkFrame:
    """A pair of exact native endpoints and an integer local A* lattice."""
    def __init__(self, a, b, angle):
        self.a, self.b = a, b
        self.c, self.s = turn(1, 0, angle)
        x, y = turn(b[0]-a[0], b[1]-a[1], -angle)
        x, y = round(x), round(y)
        if angle and abs(x) <= ROUNDING_NM:
            x = 0
        if angle and abs(y) <= ROUNDING_NM:
            y = 0
        if angle and x and y and abs(abs(x)-abs(y)) <= ROUNDING_NM:
            y = abs(x) if y > 0 else -abs(x)
        self.target = x, y

    def native(self, point):
        if point == (0, 0):
            return self.a
        if point == self.target:
            return self.b
        x, y = point
        return (self.a[0]+round(self.c*x - self.s*y),
                self.a[1]+round(self.s*x + self.c*y))

    def candidates(self, column):
        # Reuse the vertical/diagonal spine planner transposed for lateral links.
        swap = not column and abs(self.target[0]) > abs(self.target[1])
        target = self.target[::-1] if swap else self.target
        seen = set()
        for planner in (preferred_paths, column_paths) if column else (preferred_paths, _lanes):
            paths = planner((0, 0), target)
            paths.sort(key=lambda p: (len(p), sum(math.dist(x,y) for x,y in zip(p,p[1:]))))
            for path in paths:
                if tuple(path) in seen:
                    continue
                seen.add(tuple(path))
                yield [self.native(pt[::-1] if swap else pt) for pt in path]


def _lanes(origin, target):
    """Run beside the line of switch holes with two sloped entries.

    The long axis is Y here. Search relative to each endpoint so stagger
    does not force the lane to pass through the next switch or LED body.
    """
    x, y = target
    direction = 1 if y > 0 else -1
    paths = []
    for side in (-1, 1):
        for offset in range(250_000, min(abs(y)//2, 8_000_000)+1, 250_000):
            lane = (max(0,x) if side > 0 else min(0,x)) + side*offset
            spare = abs(y) - abs(lane) - abs(x-lane)
            if spare <= 0:
                break
            for lead, tail in ((0,0), (spare//4,0), (spare//2,0), (0,spare//4), (0,spare//2)):
                points = [origin]
                if lead:
                    points.append((0, direction*lead))
                points.extend([(lane,direction*(lead+abs(lane))),
                               (lane,y-direction*(tail+abs(x-lane)))])
                if tail:
                    points.append((x, y-direction*tail))
                paths.append(points+[target])
    return paths


def local_link(router, a, b, angle, layer, net, *, column=False):
    """Commit only an admitted single-face plan or a fully verified local search."""
    from .grid_search import valid_plan, _search
    if not angle or a == b or not router._candidate_source_refresh(net):
        return False
    frame = LinkFrame(a, b, angle)
    if frame.target == (0, 0):
        return False
    for path in frame.candidates(column):
        if router.expired():
            return False
        if valid_plan(router, [(layer, path)], [], net):
            router.add_path(path, layer, net)
            return True
    if column or router.expired():
        return False
    return _search(router, [((0,0),layer)], [(frame.target,layer)], net, frame=frame)
