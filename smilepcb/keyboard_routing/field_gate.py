"""Look back from the first switch row towards the two adjacent GPIO banks."""
from math import sqrt


def field_windows(points, columns, center, direction, runway, pitch):
    """Measure column entries in the first rank beyond the controller.

    Multi-land sockets contribute one window per signal. The coordinate
    system is mirrored for each approach, in integer board units.
    """
    sx, sy = direction
    cx, cy = center
    entries = []
    for net in sorted(columns):
        pads = [(sx*(x-cx), sy*(y-cy)) for x,y in points.get(net,())]
        ahead = [(x,y) for x,y in pads if x > 0 and y > 8*pitch]
        if not ahead:
            continue
        row = min(y for x,y in ahead)
        xs = [x for x,y in ahead if y-row <= pitch]
        if max(xs) < runway - 2*pitch or min(xs) > 3*runway:
            continue
        entries.append(dict(column=net, x_nm=[min(xs)-3*pitch, max(xs)+3*pitch], y_nm=row))
    return sorted(entries,key=lambda e:(e['y_nm'],e['x_nm'][0],e['column']))


def fan_back(anchor, pitch, diagonal, lanes=3):
    """Intersect equally spaced vertical field rails with a diagonal family."""
    for i in range(lanes):
        x = anchor-i*pitch
        yield x, x-diagonal+round(i*pitch*sqrt(2))


def cross_back(start, pitch, diagonal):
    """Two lanes pass below a lateral bank and peel on the reverse face."""
    for i in range(2):
        x = start+i*pitch
        y = x-diagonal-round((i+1)*pitch*sqrt(2))
        yield x,y
