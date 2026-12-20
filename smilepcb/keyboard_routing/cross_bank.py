"""Join a feeder from an adjacent pin bank to the outside of an ordered turn.

Coordinates in the local frame grow away from the chip. X is the departure
direction, Y the direction of the turn. Use the actual diagonal pitch, measured
normal to the tracks. No assumptions about the PCB origin, hand or row number.
"""
from collections import defaultdict
from dataclasses import dataclass
from math import dist, sqrt

from .polish_geometry import octile, valid_shape

MM = 1_000_000


@dataclass(frozen=True)
class Frame:
    center: tuple
    sx: int
    sy: int

    def local(self, point):
        return ((point[0]-self.center[0])*self.sx, (point[1]-self.center[1])*self.sy)

    def world(self, point):
        return (self.center[0]+point[0]*self.sx, self.center[1]+point[1]*self.sy)


@dataclass(frozen=True)
class Bank:
    frame: Frame
    layer: int
    width: int
    nets: tuple
    pitch: int
    # Each edge is a tuple of X-Y, start Y and end Y.
    inner: tuple
    outer: tuple


def banks(center, pins, tracks):
    by_frame = defaultdict(list)
    for t in tracks:
        n = t['net']
        if n not in pins or t['class']!='PCB_TRACK':
            continue
        x,y = pins[n]
        if abs(x-center[0]) <= abs(y-center[1]):
            continue
        sx = 1 if x>center[0] else -1
        a,b = sorted((t['start'], t['end']), key=lambda q:q[0]*sx)
        dx,dy = (b[0]-a[0])*sx,b[1]-a[1]
        if dx != abs(dy) or dx < 3*MM:
            continue
        frame = Frame(center,sx,1 if dy>0 else -1)
        (u,v),(z,w) = frame.local(a),frame.local(b)
        if u>abs(x-center[0]) and u<6*abs(x-center[0]):
            by_frame[frame,t['layer'],t['width']].append((u-v,v,w,n))
    candidates = []
    for (frame, layer, width), lines in by_frame.items():
        lines.sort()
        for start, first in enumerate(lines):
            if start+2>=len(lines):
                break
            step=lines[start+1][0]-first[0]
            pitch=round(step/sqrt(2))
            if pitch < 2 or not width < pitch <= 4*width:
                continue
            group=[first]
            for row in lines[start+1:]:
                if abs(row[0]-group[-1][0]-step)>max(2,width//20):
                    break
                group.append(row)
            if len(group)<3:
                continue
            names=tuple(q[3] for q in group)
            if len(set(names))!=len(names) or min(q[2] for q in group)-max(q[1] for q in group)<3*pitch:
                continue
            candidates.append(Bank(frame,layer,width,names,pitch,first[:3],group[-1][:3]))
    # Only use a real outside edge, never the gap between members.
    for b in sorted(candidates,key=lambda b:(-len(b.nets), b.nets)):
        if not any(set(b.nets)<set(c.nets) and b.frame==c.frame and b.layer==c.layer for c in candidates):
            yield b


def entrances(bank, start, outside):
    """Provide an oblique merge and a parallel departure. The far side can
    cross the open area below the chip before entering the bank through a via.
    """
    p = bank.pitch
    x,y = start
    if outside:
        q, near, far = bank.outer
        q += round(p*sqrt(2))
        low = near-p
        if y >= low or x >= q+low:
            return
        for delta in range(5):
            lane = low+delta*p//2
            turn = (q+lane,lane)
            for path in octile(start,turn):
                if len(path)==3 and path[-2][1]==lane and path[-2][0]<turn[0]:
                    yield path, (q+far-p,far-p)
    else:
        q, near, far = bank.inner
        q -= round(p*sqrt(2))
        for k in range(1,8):
            launch = y+k*p//2
            for cut in (p,2*p):
                lane = launch+cut
                if lane+5*p>far+p or q+lane<x+cut+p:
                    continue
                yield [start,(x,launch),(x+cut,lane),(q+lane,lane)],(q+far+p,far+p)


def exits(a, b, step):
    """Simple continuations, plus two diagonal shoulders around an obstacle."""
    yield from octile(a,b)
    x,y=a
    u,v=b
    if v<=y or not step:
        return
    for side in (-1,1):
        for i in range(1,1+(v-y)//step):
            rail=(min if side<0 else max)(x,u)+side*i*step
            start=y+abs(rail-x)
            end=v-abs(rail-u)
            if start+step>end:
                break
            yield [a,(rail,start),(rail,end),b]


def entry_paths(bank,start,outside):
    p=bank.pitch
    for path, end in entrances(bank,start,outside):
        turn=path[-1]
        if not valid_shape(path+[end]):
            continue
        for shift in range(0,(end[1]-turn[1]-4*p)//(p//2)+1):
            # Leave space for a via where a perpendicular rail blocks the
            # synchronized turn. Do not truncate to a decorative stub.
            delta=shift*p//2
            last=(end[0]-delta,end[1]-delta)
            yield path, last, round(dist(turn,last))
