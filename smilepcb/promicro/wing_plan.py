"""Separate the electrical scan order from the optical ranks of a tilted layout."""
from collections import defaultdict
from math import dist
from ..key_pose import turn, local
from ..keyboard_routing.spine_plan import SpineUnavailable, PITCH
from .profile import matrix


def plan(layout, origin):
    matrix(layout)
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
        for line in sorted(bank.values(),key=y):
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
