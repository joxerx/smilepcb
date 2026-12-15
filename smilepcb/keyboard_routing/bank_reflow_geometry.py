"""Geometry of a shared LQFP escape and its exits, in native nanometres."""
from math import dist, sqrt
from statistics import median

from .bank_extension import lane


def envelope(switches, step):
    """Snap the typical key pitch to the physical pin grid."""
    if len(switches) < 2 or step <= 0:
        raise ValueError("Missing switch or package pitch")
    pitch = median(min(dist(a, b) for b in switches if b != a) for a in switches)
    unit = round(pitch / step) * step
    if unit < 4 * step:
        raise ValueError("Switches too close to estimate a routing envelope")
    return unit


def fan(starts, sign, pitch, first, neck):
    """Compress the package pitch into a uniform corridor."""
    result = []
    for i, (x, y) in enumerate(starts):
        end = first + i * pitch
        a = x + sign * neck
        if y == end:
            result.append([(x, y)])
        else:
            result.append([(x, y), (a, y), (a + sign * abs(end - y), end)])
    return result


def extend(paths, sign, turn, shift, end):
    """Stagger corners by tan(22.5°) to keep the normal pitch through a bend."""
    mid = (paths[0][-1][1] + paths[-1][-1][1]) / 2
    for path in paths:
        skew = round((mid - path[-1][1]) * (sqrt(2) - 1))
        if shift < 0:
            skew = -skew
        yield path[:-1] + lane(path[-1], sign, turn, shift, end, skew)


def spread(paths, sign, pitch):
    """Widen the departure only enough for a via next to a track."""
    count = len(paths)
    spacing = paths[1][-1][1] - paths[0][-1][1]
    extra = max(0, pitch - spacing)
    for i, path in enumerate(paths):
        x, y = path[-1]
        dy = round((i - (count - 1) / 2) * extra)
        if not dy:
            yield [(x, y)]
            continue
        stagger = round(min(i, count - 1 - i) * spacing * (sqrt(2) - 1))
        a = x + sign * stagger
        yield [(x, y)] + ([(a, y)] if stagger else []) + [(a + sign * abs(dy), y + dy)]


def corners(a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    d = min(abs(dx), abs(dy))
    if not d or abs(dx) == abs(dy):
        yield [a, b]
        return
    x = d if dx > 0 else -d
    y = d if dy > 0 else -d
    yield [a, (b[0] - x, b[1] - y), b]
    yield [a, (a[0] + x, a[1] + y), b]


def sweeps(a, b, step):
    """Move a single diagonal along the interval without changing total length."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    yield from corners(a, b)
    if abs(dx) > abs(dy) and dy:
        for i in range(abs(dx) - abs(dy) - step, 0, -step):
            q = (a[0] + (i if dx > 0 else -i), a[1])
            yield [a, q, (q[0] + (abs(dy) if dx > 0 else -abs(dy)), b[1]), b]


def branch_order(starts, targets, face):
    """Take steep branches and outward exits before crossings through the pack."""
    def priority(i):
        layer, z = targets[i]
        dx, dy = (b - a for a, b in zip(starts[i], z))
        rank = 2*i + 1 - len(starts)
        return abs(dy) < abs(dx), layer == face, rank * dy < 0, abs(rank)

    return sorted(range(len(starts)), key=priority)


def exit_orders(order):
    """Bounded alternatives for a blocked group of neighboring exits."""
    seen = set()
    for candidate in (list(order), list(reversed(order)), sorted(order),
                      sorted(order, reverse=True)):
        key = tuple(candidate)
        if key not in seen:
            seen.add(key)
            yield candidate


def covers(a, b, point):
    return ((b[0]-a[0]) * (point[1]-a[1]) == (b[1]-a[1]) * (point[0]-a[0])
            and all(min(lo, hi) <= x <= max(lo, hi) for lo, hi, x in zip(a, b, point)))


def vertical_bridges(start, end, sign, step):
    """Slide the layer return along the dominant leg, leaving the last bend intact."""
    dx = (end[0] - start[0]) * sign
    height = abs(end[1] - start[1])
    direction = 1 if end[1] > start[1] else -1
    if not 0 < dx < height:
        return
    for offset in range(0, dx, step):
        takeoff = (start[0] + sign * offset, start[1])
        bend = (takeoff[0], end[1] - direction * (dx - offset))
        run = abs(bend[1] - start[1])
        # Return at the first clear point past the obstructions. Try the
        # exact corner too, even when it does not fall on the sampling grid.
        for distance in (*range(2*step, run, step), run):
            landing = (takeoff[0], start[1] + direction * distance)
            yield takeoff, landing, bend
