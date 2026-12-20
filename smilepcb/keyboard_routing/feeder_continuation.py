"""Continue ordered feeder groups between existing endpoints, in integer nm.

Work in a local frame going from the first shared rail towards the field.
Use the adjacent rail spacing as the grid for candidates, not as a substitute
for board clearances. The native caller must check contacts and ownership.
"""
from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations, product
from math import sqrt
from time import monotonic

from .bundle_geometry import paths_clear
from .follow_geometry import simplify
from .polish_geometry import shape_score, valid_shape


@dataclass(frozen=True)
class Arm:
    index: int
    path: tuple
    reverse: bool
    first: int

    @property
    def y(self):
        return self.path[self.first][1]


def windows(chains):
    """Look both ways along both axes. Via endpoints can already be spread out."""
    rails = defaultdict(list)
    for i, c in enumerate(chains):
        if not valid_shape(c['path']):
            continue
        for axis in (0, 1):
            for sign in (-1, 1):
                points = tuple((sign*p[axis], p[1-axis]) for p in c['path'])
                reverse = points[0][0] > points[-1][0]
                path = points[::-1] if reverse else points
                if path[-1][0]-path[0][0] < 10_000_000:
                    continue
                key = c['layer'], c['role'], c['width'], axis, sign
                for j, (a, b) in enumerate(zip(path, path[1:])):
                    if a[1] != b[1] or b[0]-a[0] < 6*c['width'] or path[-1][0]-a[0] < 10_000_000:
                        continue
                    rails[key].append(Arm(i, path, reverse, j))
    work = []
    for key, arms in rails.items():
        arms.sort(key=lambda t:(t.y, t.index, t.first))
        for i, a in enumerate(arms):
            end_index = i + 1
            while end_index < len(arms) and arms[end_index].y - a.y <= 3_500_000:
                end_index += 1
            for b, c in combinations(arms[i+1:end_index], 2):
                g = (a, b, c)
                if len({chains[t.index]['net'] for t in g}) != 3:
                    continue
                pitch = min(b.y-a.y, c.y-b.y)
                if not 350000 <= pitch <= 600000:
                    continue
                starts = [t.path[t.first][0] for t in g]
                end = min(t.path[-1][0] for t in g)
                span = end-max(starts)
                if span < 16*pitch:
                    continue
                overlap = min(t.path[t.first+1][0] for t in g)-max(starts)
                if abs(a.y+c.y-2*b.y) <= 2 and overlap >= 2*pitch:
                    if span-overlap >= 8*pitch:
                        work.append((0, -span, key, g, pitch, overlap))
                elif (not any(t.first for t in g) and max(starts)-min(starts) <= 8*pitch
                      and max(b.y-a.y, c.y-b.y) <= 6*pitch):
                    work.append((1, -span, key, g, pitch, 0))
    return sorted(_merge_rails(work, chains), key=lambda q:q[:3])


def _merge_rails(work, chains):
    """Keep adjacent triples together when they share two actual rails.

    Moving a subset can strand a neighbour that originally followed the same
    change in pitch. Skip ambiguous forks instead of choosing a subset by ID.
    """
    entries = defaultdict(list)
    for window in work:
        kind, _, key, group, pitch, _ = window
        if kind:
            yield window
        else:
            entries[key, pitch].append(group)
    for (key, pitch), groups in entries.items():
        following = defaultdict(list)
        preceding = defaultdict(list)
        for g in groups:
            following[g[:2]].append(g[2])
            preceding[g[1:]].append(g[0])
        for group in groups:
            if group[:2] in preceding or len(following[group[:2]]) != 1:
                continue
            while group[-2:] in following:
                tail = group[-2:]
                if len(following[tail]) != 1 or len(preceding[tail]) != 1:
                    break
                group += (following[tail][0],)
            else:
                if len({chains[t.index]['net'] for t in group}) != len(group):
                    continue
                start = max(t.path[t.first][0] for t in group)
                end = min(t.path[-1][0] for t in group)
                overlap = min(t.path[t.first+1][0] for t in group) - start
                if overlap >= 2*pitch and end-start >= max(16*pitch, overlap+8*pitch):
                    yield 0, start-end, key, group, pitch, overlap


def _turns(path):
    for a, b, c in zip(path, path[1:], path[2:]):
        if a[0] != b[0] and a[1] != b[1]:
            yield a, b, c
        if b[0] != c[0] and b[1] != c[1]:
            yield c, b, a


def shared_corners(chains):
    """Recognize common turns by *both* overlapping legs, including diagonals."""
    bends = defaultdict(list)
    for i, c in enumerate(chains):
        for a, b, z in _turns(c['path']):
            dx, dy = a[0]-b[0], a[1]-b[1]
            axis = int(z[0] == b[0])
            if abs(dx) != abs(dy) or z[1-axis] != b[1-axis]:
                continue
            key = c['layer'], axis, dx > 0, dy > 0, z[axis] > b[axis]
            bends[key].append((i, a, b, z))
    locks = defaultdict(set)
    for (_, axis, dx, dy, _), rows in bends.items():
        diag = 1 if dx == dy else -1
        project = lambda p: (p[0]+diag*p[1])/sqrt(2)
        rows.sort(key=lambda r:r[2][1-axis])
        for group in _nearby_turns(rows, axis):
            if len({chains[r[0]]['net'] for r in group}) != 3:
                continue
            def spaced(values):
                a, b, c = sorted(values)
                return min(b-a, c-b) >= 275000 and max(b-a, c-b) <= 610000 and abs(a+c-2*b) <= 61000
            if not spaced(b[1-axis] for _, a, b, z in group):
                continue
            if not spaced((b[0]-diag*b[1])/sqrt(2) for _, a, b, z in group):
                continue
            def overlap(spans):
                pairs = [sorted(pair) for pair in spans]
                return min(e for s, e in pairs)-max(s for s, e in pairs)
            if (overlap((z[axis], b[axis]) for _, a, b, z in group) >= 1999999 and
                    overlap((project(a), project(b)) for _, a, b, z in group) >= 1999999):
                for i, a, b, z in group:
                    locks[i].add((a, b, z))
    return locks


def _nearby_turns(rows, axis):
    for i, first in enumerate(rows):
        j = i + 1
        while j < len(rows) and rows[j][2][1-axis] - first[2][1-axis] <= 1_220_000:
            j += 1
        for b, c in combinations(rows[i+1:j], 2):
            yield first, b, c


def preserves(path, locks):
    """Keep the original diagonal and at least the existing straight leg."""
    for a, b, z in locks:
        if not any((u, v) == (a, b) and (w[0]-z[0])*(z[0]-b[0])+(w[1]-z[1])*(z[1]-b[1]) >= 0
                   and (w[0]-b[0])*(z[1]-b[1]) == (w[1]-b[1])*(z[0]-b[0])
                   for u, v, w in _turns(path)):
            return False
    return True


def _extend(arm, pitch):
    """Maximize a current straight, keeping the previous shoulder exactly."""
    p, i = arm.path, arm.first
    a = p[i]
    yield list(p), a[0], p[i+1][0]
    for j in range(len(p)-1, i+1, -1):
        x, y = p[j]
        dx = abs(y-a[1])
        for tail in range(0, x-dx-p[i+1][0], pitch):
            corner = x-dx-tail
            q = simplify([*p[:i+1], (corner, a[1]), (x-tail, y), *p[j:]])
            yield q, a[0], corner
            if not dx:
                break


def _cross(arm, y, pitch, offset, origin):
    """Regroup after vias on a common new axis. Slide both diagonal joins."""
    p = arm.path
    x, h = p[0]
    exits = set()
    for i, (a, b) in enumerate(zip(p, p[1:])):
        if b[0] <= a[0]:
            continue
        if a[1] != b[1]:
            if min(a[1], b[1]) <= y <= max(a[1], b[1]):
                exits.add(((a[0]+abs(a[1]-y), y), *p[i+1:]))
            continue
        delta = abs(a[1]-y)
        if not delta:
            exits.add(tuple(p[i+1:]))
            continue
        # The normal to a 45 degree run is offset by pitch*sqrt(2).
        skew = offset if a[1] < y else -offset
        step = 2*pitch
        first = ((a[0]-delta-skew+step-1)//step)*step+skew
        for stop in range(first, b[0]-delta, step):
            exits.add(((stop, y), (stop+delta, a[1]), *p[i+1:]))
        exits.add(((b[0]-delta, y), *p[i+1:]))
    exits = sorted(exits, reverse=True)
    for lead in range(2*pitch, 15*pitch, pitch):
        start = origin+lead+(offset if h > y else -offset)-abs(y-h) if y != h else x
        left = start+abs(y-h) if y != h else x
        for suffix in exits:
            right = suffix[0][0]
            if right-left < 16*pitch:
                break
            q = simplify([p[0], (start, h), (left, y), *suffix])
            yield q, left, right
        if y == h:
            break


def plan(window, locks, gap, clear, deadline):
    """Rank complete groups by additional overlap less detour and bend cost.

    On an existing axis no extra bends or length are allowed. To reunite
    staggered vias allow two bends and two pitches of detour across the group.
    """
    kind, _, key, group, pitch, old = window
    _, _, width, axis, sign = key
    if pitch < width+gap:
        return None
    def restore(arm, path):
        points = [(y, sign*x) if axis else (sign*x, y) for x, y in path]
        return points[::-1] if arm.reverse else points
    bases = [group[0].y]
    if kind:
        bases = sorted({t.y+step*pitch//2 for t in group for step in range(-4, 5)},
                       key=lambda y:sum(abs(t.y-y-i*pitch) for i, t in enumerate(group)))
    best = None
    # Bound the Cartesian product for wide banks. The generator tries the
    # longest shared spans first, so trim only after testing local clearance.
    limit = 12 if len(group) <= 4 else int(12**(4/len(group)))
    minimum = max(old+8*pitch, 16*pitch)
    original = [shape_score(t.path, 0) for t in group]
    for base in bases:
        origin = max(t.path[t.first][0]+abs(t.y-base-i*pitch) for i, t in enumerate(group))
        choices = []
        for i, t in enumerate(group):
            if monotonic() >= deadline:
                return best
            skew = round((i-1)*pitch*(sqrt(2)-1))
            rows = _cross(t, base+i*pitch, pitch, skew, origin) if kind else _extend(t, pitch)
            options = {}
            for num, (path, left, right) in enumerate(rows):
                if not num%32 and monotonic() >= deadline:
                    return best
                if right-left < minimum or len(path) > len(t.path)+2*kind or not valid_shape(path):
                    continue
                extra = shape_score(path, 0)-original[i]
                if extra > kind*3*pitch+1:
                    continue
                pts = restore(t, path)
                if tuple(pts) in options:
                    continue
                if not preserves(pts, locks.get(t.index, ())) or not clear(t.index, pts):
                    continue
                options[tuple(pts)] = (left, right, extra)
                if len(options) >= limit:
                    break
            if not options:
                break
            choices.append(list(options.items()))
        if len(choices) != len(group):
            continue
        for num, trial in enumerate(product(*choices)):
            if not num%64 and monotonic() >= deadline:
                return best
            paths, spans = zip(*trial)
            length = min(q[1] for q in spans)-max(q[0] for q in spans)
            extra = sum(q[2] for q in spans)
            turns = sum(len(p)-len(t.path) for t, p in zip(group, paths))
            if length < minimum or extra > kind*2*pitch+2 or turns > kind*2:
                continue
            score = (length-old-turns*pitch-extra, length, -extra)
            if (best is None or score > best[0]) and paths_clear(paths, [width]*len(group), gap):
                best = score, paths
    return best
