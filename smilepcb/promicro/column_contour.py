"""Collect column ends below each angled bank, from the outside in."""
import math

from ..key_pose import turn
from ..keyboard_routing.spine_plan import MX_PAD, PITCH


def _normal(point, angle):
    return turn(*point, -angle)[1]


def _join(first, second, offset):
    """Intersect two supporting lines after a common normal displacement."""
    angle, depth = first
    other, next_depth = second
    delta = math.radians(other - angle)
    y = depth + offset
    x = (math.cos(delta) * y - next_depth - offset) / math.sin(delta)
    return turn(x, y, angle)


def _guides(ends, sign, margin, terminal_y, shift):
    # In a mirrored frame, both wings run in the direction of increasing X.
    # One short column between two longer columns should branch into the
    # bundle rather than introduce a notch in every lane.
    axes, taps = [], []
    for key in ends:
        x, y = key['center_mm']
        angle = sign * key['angle_deg']
        if abs(angle) > 45 or max(key['size_u']) >= 2:
            return None
        cx, cy = turn(sign*x, y, -angle)
        axes.append((angle, cy + margin))
        taps.append(cx + sign * MX_PAD)
    for i in range(1, len(axes)-1):
        angle, depth = axes[i]
        if axes[i-1][0] == angle == axes[i+1][0]:
            axes[i] = angle, max(depth, min(axes[i-1][1], axes[i+1][1]))

    # At a recessed thumb row a 45 degree step can be longer than
    # the span between taps. Extend the shorter feeder(s) instead of
    # letting the common diagonal run backwards over the previous tap.
    for run, step in ((range(1, len(axes)), 1), (range(len(axes)-2, -1, -1), -1)):
        for i in run:
            j = i - step
            angle, depth = axes[i]
            if axes[j][0] == angle:
                span = abs(taps[i] - taps[j])
                limit = max(0., span - .5 * PITCH)
                axes[i] = angle, max(depth, axes[j][1] - limit)

    lines = [axes[0]]
    starts = [0]
    for i, (angle, depth) in enumerate(axes[1:], 1):
        prev, last = lines[-1]
        if abs(angle-prev) > 45:
            return None
        if angle == prev:
            step = depth - last
            if abs(step) < .001:
                starts.append(len(lines)-1)
                continue
            # Keep the common 45 degree jog between the two feeder taps.
            pivot = turn((taps[i-1]+taps[i])/2 + shift, (depth+last)/2, angle)
            diagonal = angle + math.copysign(45, step)
            lines.append((diagonal, _normal(pivot, diagonal)))
        elif abs(angle-prev) < .001:
            return None
        starts.append(len(lines))
        lines.append((angle, depth))
    # Leave the existing through-layer bridge bank and vertical bus intact.
    if lines[-1][0] <= 0:
        return None
    lines.append((0, terminal_y))
    return lines, starts, taps


def contour(ends, ports, sign, pitch, margin, bevel=1.65, shift=0.):
    """Return the entire bank or no proposal. No partial edits to a board."""
    columns = sorted(ends, reverse=True)
    if len(columns) < 2:
        return None
    y0 = ports[columns[0]][1] - pitch * columns[0]
    keys = [ends[c] for c in columns]
    plan = _guides(keys, sign, margin, y0, shift)
    if plan is None:
        return None
    guides, starts, taps = plan
    paths = {}
    for c, key, start, tap in zip(columns, keys, starts, taps):
        offset = pitch * c
        angle, depth = guides[start]
        foot = depth + offset
        _, cy = turn(sign * key['center_mm'][0], key['center_mm'][1], -angle)
        # Keep the diagonal outside the LED cutout.
        if foot - bevel < cy + .32 * PITCH:
            return None
        path = [turn(tap, foot-bevel, angle), turn(tap+bevel, foot, angle)]
        path.extend(_join(a,b,offset) for a,b in zip(guides[start:],guides[start+1:]))
        x,y = ports[c]
        path.append((sign*x,y))
        # Reject reversed, clipped or sub-millimetre lanes on a tight bank.
        if any(b[0] <= a[0] or math.dist(a,b) < 1. for a,b in zip(path[1:],path[2:])):
            return None
        paths[c] = [(sign*u,v) for u,v in path]
    return paths
