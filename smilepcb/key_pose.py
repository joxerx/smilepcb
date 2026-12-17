"""KLE uses clockwise angles on a downward Y axis. KiCad uses the opposite sign."""
from math import cos, radians, sin


def turn(x, y, angle):
    if not angle:
        return x, y
    theta = radians(angle)
    c, s = cos(theta), sin(theta)
    return c*x - s*y, s*x + c*y


def local(key, dx, dy):
    x, y = key["center_mm"]
    a, b = turn(dx, dy, key.get("angle_deg", 0))
    return (x + a, y + b) if not key.get("angle_deg") else (round(x+a, 6), round(y+b, 6))


def led_site(key):
    return local(key, 0, 5.08)


def canonicalize_pads(footprint):
    """Use KiCad's local integer pad coordinates before planning any copper.

    Rotating a footprint rounds the board position. Saving writes the
    inverse transform and loading applies the forward transform once more.
    Make this round trip here so the native handoff can stay exact.
    """
    if footprint.GetOrientationDegrees() % 90:
        for pad in footprint.Pads():
            pad.SetFPRelativePosition(pad.GetFPRelativePosition())


def aperture_point(key, pos, center):
    sign = -1 if key["matrix"][0] % 2 == 0 else 1
    dx, dy = turn(sign*pos.x, sign*pos.y, key.get("angle_deg", 0))
    return center.x + round(dx), center.y + round(dy)


def _overlap(first, second):
    # Separating axes for the actual oriented rectangles. Ignore sub-grid
    # roundoff in KLE's six-decimal rotations and offsets (2e-6 u = 38 nm).
    for angle in (first[2], second[2]):
        for axis in (angle, angle + 90):
            u, v = turn(1, 0, axis)
            def extent(rect):
                x, y, _, corners = rect
                values = [u*a + v*b for a, b in corners]
                return min(values), max(values)
            a, b = extent(first)
            c, d = extent(second)
            if min(b, d) - max(a, c) <= 2e-6:
                return False
    return True


def rotated_keys(raw, poses):
    """Separate KLE cursor rows from electrical rows for column stagger.

    A new cursor row may contain just one key. Group top edges in the
    unrotated KLE frame into one-pitch bands, then sort each by board X.
    """
    rects = []
    for (x, y, w, h, _, _, _), (rx, ry, angle) in zip(raw, poses):
        if w != 1 and h != 1:
            raise ValueError("Compound wide and tall keys are unsupported")
        dx, dy = turn(float(x + w/2 - rx), float(y + h/2 - ry), angle)
        cx, cy = float(rx) + dx, float(ry) + dy
        corners = []
        for i in (-1, 1):
            for j in (-1, 1):
                a, b = turn(i*float(w)/2, j*float(h)/2, angle)
                corners.append((cx+a, cy+b))
        rect = cx, cy, angle, corners
        if any(_overlap(other, rect) for other in rects):
            raise ValueError("Overlapping rotated key envelopes")
        rects.append(rect)
    xs, ys = zip(*(point for rect in rects for point in rect[3]))
    left, top = min(xs), min(ys)
    if max(xs)-left > 32 + 1e-9 or max(ys)-top > 10 + 1e-9:
        raise ValueError("Keyboard exceeds the supported 32u by 10u envelope")
    bands = []
    for i in sorted(range(len(raw)), key=lambda k: raw[k][1]):
        if not bands or raw[i][1] - raw[bands[-1][0]][1] >= 1:
            bands.append([])
        bands[-1].append(i)
    cells = {i: [row, col] for row, band in enumerate(bands)
             for col, i in enumerate(sorted(band, key=lambda k: rects[k][0]))}
    keys = []
    for i, (rect, entry) in enumerate(zip(rects, raw)):
        cx, cy, angle, corners = rect
        w, h = map(float, entry[2:4])
        x, y = cx-left, cy-top
        sx, sy = zip(*corners)
        keys.append(dict(id=i+1, matrix=cells[i], label=entry[-1], angle_deg=angle,
                         size_u=[w, h], position_u=[x-w/2, y-h/2],
                         center_mm=[round(x*19.05, 6), round(y*19.05, 6)],
                         bounds_u=[min(sx)-left, min(sy)-top, max(sx)-left, max(sy)-top]))
    return keys, len(bands)
