"""Small fixed-terminal repairs for folded tracks in completed layouts."""
import math
from .bundle_geometry import paths_clear
from .follow_geometry import direction, simplify
from .polish_geometry import octile, shape_score


def retained_ends(old, new):
    """Portions of the two terminal segments already on the same copper."""
    for i, j in ((0, 1), (-1, -2)):
        a, b = old[i], old[j]
        c = new[j]
        if (a == new[i] and direction(a, b) == direction(a, c)
                and math.dist(a, c) <= math.dist(a, b)):
            yield (a, c) if i == 0 else (c, a)


def corners(path, width):
    """Return indices of reversals, square turns and sub-width jogs."""
    bad = set()
    for i, (a, b, c) in enumerate(zip(path, path[1:], path[2:]), 1):
        dot = (a[0]-b[0])*(c[0]-b[0]) + (a[1]-b[1])*(c[1]-b[1])
        if dot >= 0 or min(math.dist(a, b), math.dist(b, c)) < width:
            bad.add(i)
    return bad


def stair_shortcuts(path, width):
    """Collapse a brief A-B-A-B staircase without shifting either long rail."""
    for i in range(len(path)-4):
        a, b, c, d, e = path[i:i+5]
        if max(math.dist(b, c), math.dist(c, d)) > 5*width:
            continue
        u, v = direction(a, b), direction(b, c)
        if (u != direction(c, d) or v != direction(d, e)
                or u == v or u[0]*v[0]+u[1]*v[1] != 1):
            continue
        # Translate the intervening parallel step back onto the first rail.
        joint = b[0]+d[0]-c[0], b[1]+d[1]-c[1]
        yield (*path[:i+1], joint, *path[i+4:])


def _links(a, b):
    """Slide the diagonal between straight approaches, including both extremes."""
    yield from octile(a, b)
    dx, dy = b[0]-a[0], b[1]-a[1]
    short, long = sorted((abs(dx), abs(dy)))
    if short == 0 or long == short:
        return
    sx, sy = (1 if dx > 0 else -1), (1 if dy > 0 else -1)
    for cut in (short//2, short//3):
        yield [a, (a[0], b[1]-sy*cut), (a[0]+sx*cut, b[1]), b]
        yield [a, (b[0]-sx*cut, a[1]), (b[0], a[1]+sy*cut), b]
    straight = (sx, 0) if abs(dx) > abs(dy) else (0, sy)
    for vx, vy, span in ((*straight, long-short), (sx, sy, short)):
        for t in (span//2, span//4, 3*span//4):
            yield [a, (a[0]+vx*t, a[1]+vy*t),
                   (b[0]-vx*(span-t), b[1]-vy*(span-t)), b]


def _returns(path, i, j):
    """Turn between opposing rails with a straight section between two chamfers."""
    a, b = path[i], path[j]
    ux, uy = direction(a, path[i+1])
    if abs(ux)+abs(uy) != 1 or direction(path[j-1], b) != (-ux, -uy):
        return
    along = (b[0]-a[0])*ux + (b[1]-a[1])*uy
    across = (b[1]-a[1])*ux - (b[0]-a[0])*uy
    if not across:
        return
    def point(u, v):
        return a[0]+u*ux-v*uy, a[1]+u*uy+v*ux
    for advance in (0, abs(across)//4, abs(across)//2, abs(across)):
        u = max(0, along) + advance
        for cut in (abs(across)//3, abs(across)//4):
            v = cut if across > 0 else -cut
            yield [a, point(u, 0), point(u+cut, v), point(u+cut, across-v), point(u, across), b]


def _entry(path, pads):
    """Measure exposed turns within the long axis of a terminal pad."""
    for a, b in ((path[0], path[1]), (path[-1], path[-2])):
        if a in pads:
            dx, dy = abs(a[0]-b[0]), abs(a[1]-b[1])
            if dx and dy:
                yield 1
            else:
                yield int(max(dx, dy) < pads[a][int(bool(dy))] // 2)


def _bevel_remaining(points, width, original_squares):
    """A distant existing right angle must not veto an independent pad repair."""
    out = [points[0]]
    for a, b, c in zip(points, points[1:], points[2:]):
        u, v = direction(b, a), direction(b, c)
        if (b, u, v) in original_squares:
            step = min(2*width, max(map(abs, (a[0]-b[0], a[1]-b[1])))//3,
                       max(map(abs, (c[0]-b[0], c[1]-b[1])))//3)
            if step >= width:
                out.extend((b[0]+x*step, b[1]+y*step) for x, y in (u, v))
                continue
        out.append(b)
    return (*out, points[-1])


def alternatives(path, width, coverage=None, pads=None):
    """Shortcuts through a local defect, never trading a good turn for another."""
    path = simplify(path)
    pads = pads or {}
    bad = corners(path, width)
    entry = sum(_entry(path, pads))
    if not bad and not entry:
        options = [q for q in stair_shortcuts(path, width) if paths_clear([q], [width], 0)]
        if not coverage or not options:
            return options
        limit = coverage(path)
        return [q for run, q in sorted(((coverage(q), q) for q in options), reverse=True)
                if run >= limit]
    limit = shape_score(path, 0)
    windows = {(i, j) for k in bad for i in range(max(0, k-5), k)
               for j in range(k+1, min(len(path), k+6))}
    if entry:
        for n in range(2, min(5, len(path))):
            windows.update(((0, n), (len(path)-1-n, len(path)-1)))
    old_run = coverage(path) if coverage else 0
    squares = {(b, direction(b, a), direction(b, c))
               for a, b, c in zip(path, path[1:], path[2:])
               if (a[0]-b[0])*(c[0]-b[0]) + (a[1]-b[1])*(c[1]-b[1]) == 0}
    best = {}
    seen = set()
    for i, j in sorted(windows):
        for bridge in (*_links(path[i], path[j]), *_returns(path, i, j)):
            candidate = tuple(simplify([*path[:i], *bridge, *path[j+1:]]))
            if len(candidate) > len(path) + int(bool(entry)):
                continue
            if squares:
                candidate = _bevel_remaining(candidate, width, squares)
            if candidate in seen:
                continue
            seen.add(candidate)
            if shape_score(candidate, 0) > limit + 1 or not paths_clear([candidate], [width], 0):
                continue
            flaws = len(corners(candidate, width))
            approach = sum(_entry(candidate, pads))
            if (flaws, approach) >= (len(bad), entry):
                continue
            run = coverage(candidate) if coverage else 0
            # A return can get credit for two runs in the wrong direction.
            # Charge lost adjacency, but allow cutting away both sides of a detour.
            saved = limit - shape_score(candidate, 0)
            if run + width + saved / 2 < old_run:
                continue
            best[candidate] = (flaws, approach, shape_score(candidate, 2*width) - run, j-i)
    return sorted(best, key=lambda p: (best[p], p))
