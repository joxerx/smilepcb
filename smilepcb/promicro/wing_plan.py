"""Separate the electrical scan order from the optical ranks of a tilted layout."""
from collections import defaultdict
from math import dist
from ..key_pose import turn, local
from ..keyboard_routing.spine_plan import SpineUnavailable, PITCH
from .profile import matrix


def plan(layout, origin, *, physical_rows=False):
    matrix(layout, physical_rows=physical_rows)
    keys = {k['id']:k for k in layout['keys']}
    sides = defaultdict(lambda: defaultdict(list))
    for i,k in keys.items():
        x,y = k['center_mm']
        sides[x>origin[0]][k['matrix'][0]].append(i)
    if len(sides)!=2:
        raise SpineUnavailable('Expected keys on both sides of the module')
    def x(i):
        return keys[i]['center_mm'][0]
    def y(line):
        return sum(keys[i]['center_mm'][1] for i in line)/len(line)
    def across(i,j):
        a,b=keys[i],keys[j]
        if a['angle_deg']!=b['angle_deg']:
            return float('inf')
        return abs(turn(*(u-v for u,v in zip(a['center_mm'],b['center_mm'])),-a['angle_deg'])[1])
    ranks=[]
    for side,bank in sorted(sides.items()):
        # A lone outer switch can belong to a different electrical rank.
        # Join it to the adjacent optical rank when it lines up better.
        optical_rows = [] if physical_rows else sorted(bank.values(), key=y)
        for line in optical_rows:
            line.sort(key=lambda i:abs(x(i)-origin[0]))
            if len(line)<2 or across(line[-1],line[-2])<.65*PITCH:
                continue
            i=line[-1]
            options=[(dist(keys[i]['center_mm'],keys[j]['center_mm']),r)
                     for r,other in bank.items() if other is not line for j in other
                     if abs(x(j)-origin[0])<abs(x(i)-origin[0]) and across(i,j)<PITCH*.38]
            if options and min(options)[0]<PITCH*2.25:
                bank[min(options)[1]].append(line.pop())
        ranks.extend(sorted((sorted(row,key=x) for row in bank.values()),key=y,reverse=side))
    # Two possible directions per rank. Minimize jumps between intact ranks.
    paths=[(0,local(keys[ranks[0][-1]],0,0),[])]
    for row in ranks:
        choices=[]
        for sign in (1,-1):
            a,b=(keys[i]['center_mm'] for i in (row[::sign][0],row[::sign][-1]))
            cost,path=min((cost+dist(end,a),prior+[sign]) for cost,end,prior in paths)
            choices.append((cost,b,path))
        paths=choices
    signs=min(paths)[2]
    layout['rgb_order']=[i for line,s in zip(ranks,signs) for i in line[::s]]
    return dict(center=origin,rows=ranks,signs=signs,top_module=True,wings=True)


def cells(layout,parts,spec):
    by_ref={p['ref']:p for p in parts}
    directions={i:s for row,s in zip(spec['rows'],spec['signs']) for i in row}
    for k in layout['keys']:
        i=str(k['id'])
        sign=directions[k['id']]
        def put(ref,x,y,rot):
            by_ref[ref+i].update(pcb=list(local(k,x,y)),rotation=rot-k['angle_deg'],side='B.Cu')
        # Row pullup -> diode anode -> switch -> selected low decoder output.
        d=by_ref['D'+i]
        d['nets']['1'],d['nets']['2']=d['nets']['2'],d['nets']['1']
        d.update(footprint='Diode_SMD:D_SOD-323',value='1N4148WS')
        put('D',3.16,1.34,90)
        if not layout['rgb']:
            continue
        put('LED',0,5.18,180 if sign>0 else 0)
        put('C_LED',sign*4.9,5.18+sign*.75,180 if sign>0 else 0)
        by_ref['C_LED'+i]['footprint']='Capacitor_SMD:C_0402_1005Metric'


def data_path(dx, dy, direction):
    """Route in the left switch's frame. Both orientations have the same
    L-to-R endpoint offsets. Include the LED's pin offset in the bank step
    before picking the bend, so the exit cannot double back on the entry.
    """
    from math import copysign, sqrt
    start = (2.725, 4.43)
    end = (dx - 2.725, dy + 5.93)
    rise = end[1] - start[1]
    if abs(rise) < 1e-6:
        return start, end
    # Hold the diagonal parallel to the adjacent supply and row lanes.
    # Preserve the existing short escape on level ranks.
    axis = dx / 2 - copysign(sqrt(2) - 1, dy) * (5.18 - 4.8)
    if abs(dy) < 1e-6:
        axis = dx - 6.725 if direction > 0 else 6.725
    radius = abs(rise) / 2
    # On a downward step the diagonal passes a capacitor ground via
    # at (+6.34, +5.93) or its opposite at (-6.34, +4.43). Keep the
    # trace outside the via radius, copper gap and a small grid reserve.
    if rise > 0:
        escape = 6.34 - 1.50 + sqrt(2) * (.25 + .15 + .09 + .05)
        if direction > 0:
            axis = max(axis, escape + radius)
        else:
            axis = min(axis, dx - escape - radius)
    return start, (axis - radius, start[1]), (axis + radius, end[1]), end


def fan_paths(a, b, sign):
    """Join two fanned switch cells along their own axes, in board coordinates.

    The two local X axes meet between the switches. Every parallel lane
    turns on the same angle bisector. If the bend would reach a component,
    leave the pair to the channel solver instead of forcing a template.
    """
    from math import cos, radians, sin, tan

    delta = (b['angle_deg'] - a['angle_deg'] + 180) % 360 - 180
    if not 1e-3 < abs(delta) <= 45:
        return None
    theta = radians(delta)
    dx, dy = turn(*(v - u for u, v in zip(a['center_mm'], b['center_mm'])),
                  -a['angle_deg'])
    # Center spacing projected onto the bisector's normal.
    span = dx * cos(theta/2) + dy * sin(theta/2)
    if not .96 * PITCH <= span <= 1.5 * PITCH:
        return None
    right = dy / sin(theta)
    left = dx - right * cos(theta)
    slope = tan(theta/2)

    def corner(y):
        return left - y * slope

    # The data pads have a 1.50 mm transverse offset. Trim both tangent
    # legs equally so the diagonal is 45 degrees in one switch frame and
    # turns by at most 45 degrees in the other, even on mirrored banks.
    source, sink = 4.43, 5.93
    trim = (sink - source) / (2 * cos(theta/2)**2 * tan(radians(45) - abs(theta)/2))
    height = 7.65 if sign > 0 else 3.07
    data_left = corner(source) - trim
    data_right = right - sink * slope - trim
    # Leave all vertices outside the LED, capacitor and ground via cluster.
    clear = min(left, right) - max(2.39 * slope, height * slope)
    if min(clear, data_left, data_right) < 6.75:
        return None

    def lane(x, y):
        return local(a, x, y), local(a, corner(y), y), local(b, x, y)

    data = (local(a, 2.725, source), local(a, data_left, source),
            local(b, -data_right, sink), local(b, -2.725, sink))
    return lane(3.16, 2.39), lane(sign * 2.725, height), data


def clear_rank_gap(a, b, dx, dy, keys):
    """A long opening can absorb more stagger than adjacent cells.

    Allow a 45-degree step only if the diagonal fits between two half
    cells with room for the lane offsets. Reject openings occupied by
    any other switch envelope, including a rotated or wide key.
    """
    from math import cos, radians, sin

    if dx - abs(dy) < 1.25 * PITCH:
        return False
    lower = min(0, dy) + 2.39 - .5
    upper = max(0, dy) + 7.65 + .5
    for k in keys:
        if k['id'] in (a['id'], b['id']):
            continue
        x, y = turn(*(p - q for p, q in zip(k['center_mm'], a['center_mm'])),
                    -a['angle_deg'])
        rotation = radians(k['angle_deg'] - a['angle_deg'])
        c, s = abs(cos(rotation)), abs(sin(rotation))
        w, h = k['size_u']
        half_x = (c*w + s*h) * PITCH / 2
        half_y = (s*w + c*h) * PITCH / 2
        if -half_x < x < dx + half_x and lower - half_y < y < upper + half_y:
            return False
    return True
