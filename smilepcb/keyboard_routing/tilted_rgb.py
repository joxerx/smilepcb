"""Fit local LED data paths alongside an established, frame-supported carrier."""

from heapq import nlargest
from itertools import product
from math import atan2, degrees, dist, remainder

from .cluster_axes import ROUNDING_NM
from .follow_geometry import simplify
from .tilted_bundles import Guide, MM, NEAR, PARALLEL, dot, edges, offset, relation, sub, unit

KEY_PITCH = 19.05 * MM
MIN_RUN = 7 * MM


def _local_axis(ref, points, switches):
    """Require two adjacent switches and stay within their rotated cluster."""
    heading = degrees(atan2(ref.b[1] - ref.a[1], ref.b[0] - ref.a[0]))
    if abs(remainder(heading, 90)) < .01:
        return False

    previous = set()
    for point in points:
        neighbors = sorted(switches, key=lambda switch: dist(point, switch[0]))[:2]
        if len(neighbors) != 2 or dist(point, neighbors[0][0]) > KEY_PITCH:
            return False
        for position, angle in neighbors:
            if abs(remainder(heading + angle, 90)) >= .01:
                return False
        support = {position for position, _ in neighbors}
        if len(support) < 2 or dist(*support) > 2 * KEY_PITCH:
            return False
        if previous and not any(dist(a, b) <= 2 * KEY_PITCH for a, b in product(previous, support)):
            return False
        previous = support
    return True


def _octile(delta, u, v):
    x, y = abs(dot(delta, u)), abs(dot(delta, v))
    return min(x, y, abs(x - y)) <= 2 * ROUNDING_NM


def _approaches(origin, elbow, ref, lane, sign):
    """Join the shared straight using an old ray or a short local miter."""
    u, v = ref.frame()
    h = lane - dot(sub(origin, ref.a), v)
    if abs(h) < 3:
        return [origin]

    result = set()
    ray = unit(origin, elbow)
    transverse = dot(ray, v)
    if abs(transverse) > .1 and sign * dot(ray, u) >= -.15:
        travel = h / transverse
        # Sliding a long existing approach slightly can avoid an extra
        # short bend. Limit the added run, not the length already present.
        if .15 * MM <= travel <= dist(origin, elbow) + 2 * MM:
            end = offset(origin, ray, travel)
            before, after = sub(elbow, origin), sub(end, origin)
            for x, y in ((u, v), ((1, 0), (0, 1))):
                if _octile(before, x, y) and _octile(after, x, y):
                    result.add(end)
    if .15 * MM <= abs(h) <= 4 * MM:
        result.add(offset(offset(origin, v, h), u, sign * abs(h)))
    return sorted(result)


def _windows(chain, k):
    """Keep the replacement close to the observed overlap and its two entries."""
    path = chain['path']
    for i, j in product(range(max(0, k - 2), k + 1), range(k + 1, min(len(path), k + 4))):
        if j - i < 2:
            continue
        if any(dist(*e) > 10 * MM for e in (*edges(path[i:k + 1]), *edges(path[k + 1:j + 1]))):
            continue
        yield dict(chain, path=path[i:j + 1], ids=chain['ids'][i:j])


def _fit(window, ref, core, old_run):
    u, v = ref.frame()
    path = window['path']
    heights = [dot(sub(q, ref.a), v) for q in core]
    sign = 1 if sum(heights) > 0 else -1
    low, high = sorted(sign * h for h in heights)
    if low <= 0:
        return
    lanes = {round(h) for h in (low, high, (low + high) / 2)}
    lanes.update(range(max(250_000, round(low - .5 * MM)), min(3 * MM, round(high + .5 * MM)) + 1, 125_000))
    lanes.update(round(sign * dot(sub(q, ref.a), v)) for q in (path[0], path[-1]))
    old_length = sum(dist(*e) for e in edges(path))
    for height in sorted(lanes):
        if not 250_000 <= height <= 3 * MM:
            continue
        lane = sign * height
        entries = _approaches(path[0], path[1], ref, lane, 1)
        exits = _approaches(path[-1], path[-2], ref, lane, -1)
        for start, end in product(entries, exits):
            if dot(sub(end, start), u) < .8 * old_run:
                continue
            cosine, run, _ = relation(ref.a, ref.b, start, end)
            if cosine < PARALLEL or run < .8 * old_run:
                continue
            new = [path[0], start, end, path[-1]]
            if start == path[0]:
                new.pop(0)
            if end == path[-1]:
                new.pop()
            if any(dot(unit(a, b), unit(b, c)) < -.01 for a, b, c in zip(new, new[1:], new[2:])):
                continue
            delta = sum(dist(*e) for e in edges(new)) - old_length
            if delta > .75 * MM:
                continue
            # When both ends fit the same lane, prefer removing more bends.
            saved = len(path) - len(new)
            score = run - .4 * delta - .15 * abs(height - (low + high) / 2) + .4 * MM * saved
            yield score, dict(window, new=new), ref, height, 0


def _exact_path(chain, tracks):
    """Recover the segment boundaries dropped by native chain simplification."""
    if len(chain['path']) < 2 or not chain['ids'] or len(set(chain['ids'])) != len(chain['ids']):
        return
    path = [chain['path'][0]]
    for uid in chain['ids']:
        t = tracks.get(uid)
        if not t or t['class'] != 'PCB_TRACK' or any(t[k] != chain[k] for k in ('net', 'layer', 'width')):
            return
        a, b = tuple(t['start']), tuple(t['end'])
        if a == b or path[-1] not in (a, b):
            return
        path.append(b if a == path[-1] else a)
    if len(set(path)) == len(path) and simplify(path) == chain['path']:
        return path


def rgb_continuations(field, tracks, chains, carriers, *, expired):
    """Offer bounded, same-face plans around an incumbent aligned carrier."""
    switches = [(tuple(fp['position']), fp['rotation']) for fp in field.get('footprints', {}).values()
                if fp['ref'].startswith('SW') and fp['ref'][2:].isdigit()]
    refs = []
    for uid in sorted(carriers):
        t = tracks[uid]
        a, b = sorted((tuple(t['start']), tuple(t['end'])))
        if dist(a, b) >= MIN_RUN:
            refs.append((uid, Guide(t['net'], t['layer'], a, b)))
    for chain in chains:
        if expired():
            return
        path = _exact_path(chain, tracks)
        if path is None:
            continue
        chain = dict(chain, path=path)
        for k, (a, b) in enumerate(edges(chain['path'])):
            if dist(a, b) < MIN_RUN:
                continue
            if expired():
                return
            for uid, ref in refs:
                if ref.net == chain['net'] or ref.layer != chain['layer']:
                    continue
                cosine, run, gap = relation(ref.a, ref.b, a, b)
                if not NEAR <= cosine < PARALLEL or run < MIN_RUN or gap > 3 * MM:
                    continue
                if not _local_axis(ref, (a, offset(a, unit(a, b), dist(a, b) / 2), b), switches):
                    continue
                oriented, index = chain, k
                if dot(sub(b, a), ref.frame()[0]) < 0:
                    oriented = dict(chain, path=chain['path'][::-1], ids=chain['ids'][::-1])
                    index = len(chain['ids']) - 1 - k
                options = (option for window in _windows(oriented, index)
                           for option in _fit(window, ref, (a, b), run))
                top = nlargest(96, options, key=lambda option: option[0])
                for score, move, guide, base, pitch in top:
                    yield score, [dict(move, rgb_carrier=uid)], guide, base, pitch
