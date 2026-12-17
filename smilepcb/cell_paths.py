"""Octile escapes in the same local frame as the mounted key assembly."""
from .key_pose import turn


def cell_paths(a, b, angle, step=250000):
    """Native nanometres. Offer two elbow orders, then chamfered bypasses.

    Never rotate absolute board coordinates. Keeping the pad endpoints exact
    avoids accumulating a rounding error along a row of tilted switches.
    """
    dx, dy = turn(b[0]-a[0], b[1]-a[1], -angle)
    x, y = round(dx), round(dy)
    if not (x or y):
        return
    def board(i, j):
        if (i,j) == (0,0):
            return a
        if (i,j) == (x,y):
            return b
        u,v = turn(i,j,angle)
        return a[0]+round(u), a[1]+round(v)
    def path(*points):
        line = []
        for vertex in (a, *(board(*q) for q in points), b):
            if not line or line[-1] != vertex:
                line.append(vertex)
        return line

    same = min(abs(x),abs(y))
    i = same if x >= 0 else -same
    j = same if y >= 0 else -same
    yield path((i,j))
    yield path((x-i,y-j))
    yield path((0,y))
    yield path((x,0))
    swap = abs(y)>abs(x)
    w, h = (y,x) if swap else (x,y)
    def frame(i,j):
        return (j,i) if swap else (i,j)
    for n in range(1,17):
        for sign in (-1,1):
            level = (max(0,h) if sign>0 else min(0,h)) + n*step*sign
            for cut in (2*step,step,0):
                if cut > n*step or 2*cut >= abs(w):
                    continue
                side = cut if w>0 else -cut
                yield path(frame(0,level-sign*cut), frame(side,level),
                           frame(w-side,level), frame(w,level-sign*cut))
