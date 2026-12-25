"""Geometry exchange for the local two-layer negotiated maze."""
from pathlib import Path
import subprocess,time
from ..keyboard_routing.native_graph import copper_graph
from ..native_worker import p

def extract(board,x0,y0,box,scope=None,returns=False,keepouts=()):
    from collections import defaultdict
    layers={p.F_Cu:1,p.B_Cu:2}
    def point(a):return a.x/1e6-x0,a.y/1e6-y0
    # Contact groups include the existing trunks. Any point sufficiently
    # inside copper in the local window can be the start of the new leg.
    names={q.GetNetname() for f in board.GetFootprints() for q in f.Pads() if q.GetNumber()}
    names.discard('GND')
    if scope is not None:names.intersection_update(scope)
    graph=copper_graph(board,names,include_zones=False)
    members=defaultdict(list)
    nodes=graph['nodes']
    for group in graph['groups'].values():
        n=nodes[group[0]]['net']
        members[n].append([nodes[k]['item'] for k in group])
    if scope is not None:
        def touches(o):
            bb=o.GetBoundingBox()
            return bb.GetRight()/1e6>x0+box[0] and bb.GetLeft()/1e6<x0+box[2] and bb.GetBottom()/1e6>y0+box[1] and bb.GetTop()/1e6<y0+box[3]
        members={n:[g for g in groups if any(map(touches,g))] for n,groups in members.items()}
    if scope is None and returns:
        # Remote logic packages sit in narrow front-side channels. Reserve their
        # return paths to the distributed ground vias while signals can still move.
        anchors=[v for v in board.GetTracks() if isinstance(v,p.PCB_VIA) and v.GetNetname()=='GND']
        remote=[q for f in board.GetFootprints() if f.GetReference().startswith(('U_RGB','C_RGB','R_RGB'))
                for q in f.Pads() if q.GetNetname()=='GND']
        members['GND']=[anchors]+[[q] for q in sorted(remote,key=lambda q:point(q.GetPosition()))]
    nets=sorted(n for n,v in members.items() if len(v)>1)
    if len(nets)>60:raise ValueError('Too many local nets')
    codes={n:i+1 for i,n in enumerate(nets)}
    groups={}
    for n in nets:
        for i,group in enumerate(members[n],1):
            for item in group:groups[item.m_Uuid.AsString()]=i
    # Solid edge cutouts, expressed in the routing window's reference frame.
    records=[(0,0,3,4,*rect,0.) for rect in keepouts]
    def add(o,mask,typ,x,y,u,v,r,force=0):
        i=codes.get(o.GetNetname(),0) if not force else 0
        g=groups.get(o.m_Uuid.AsString(),0) if not force else 0
        if max(x,u)+r<box[0]-1 or min(x,u)-r>box[2]+1 or max(y,v)+r<box[1]-1 or min(y,v)-r>box[3]+1:return
        records.append((i,g,mask,typ,round(x,6),round(y,6),round(u,6),round(v,6),round(r,6)))
    for f in board.GetFootprints():
        for o in f.Pads():
            mask=sum(value for face,value in layers.items() if o.IsOnLayer(face))
            x,y=point(o.GetPosition())
            if o.GetNumber() and mask:
                b=o.GetBoundingBox()
                if o.GetShape()==p.PAD_SHAPE_CIRCLE:
                    add(o,mask,2,x,y,x,y,o.GetSize().x/2e6)
                else:
                    # Rotated corners of the bounding box are not valid targets.
                    # Keep the conservative obstacle but land in the inscribed disk.
                    r=min(o.GetSize().x,o.GetSize().y)/2e6 if o.GetOrientationDegrees()%90 else 0.
                    add(o,mask,6 if r else 1,b.GetLeft()/1e6-x0,b.GetTop()/1e6-y0,b.GetRight()/1e6-x0,b.GetBottom()/1e6-y0,r)
            if o.HasDrilledHole():
                add(o,3,3,x,y,x,y,max(o.GetDrillSize().x,o.GetDrillSize().y)/2e6)
        for obj in f.GraphicalItems():
            if obj.GetLayer()!=p.Edge_Cuts:continue
            bb=obj.GetBoundingBox()
            records.append((0,0,3,4,bb.GetLeft()/1e6-x0,bb.GetTop()/1e6-y0,bb.GetRight()/1e6-x0,bb.GetBottom()/1e6-y0,0.))
    for o in board.GetTracks():
        if isinstance(o,p.PCB_VIA):
            x,y=point(o.GetPosition())
            add(o,3,5,x,y,x,y,o.GetWidth(p.F_Cu)/2e6)
        else:
            add(o,layers[o.GetLayer()],0,*point(o.GetStart()),*point(o.GetEnd()),o.GetWidth()/2e6)
    lines=[' '.join(map(str,box)),str(len(nets))]
    for n in nets:
        w=2 if n in ('+5V','+5V_RGB','VRAW_USB') else 1 if n=='+3V3' else 0
        lines.append(f'{n} {w} {len(members[n])}')
    lines+=[' '.join(map(str,r)) for r in sorted(records)]
    return '\n'.join(lines)+'\n'

def solve(b,exe,deadline):
    x=b.x
    y=b.y-6.50
    if not b.framed:
        return wire(b,exe,deadline,x,y,(-17.,-12.,17.,round(b.H+2-y,6)))
    from .frame import west_nets
    wire(b,exe,deadline,0,0,(b.border[0][0]+.575,b.border[0][1]+.725,35.,b.border[2][1]),west_nets(b))
    wire(b,exe,deadline,x,y,(-27.,-12.,27.,round(b.border[2][1]-y,6)))

def wire(b,exe,deadline,x,y,box,scope=None,*,keepouts=()):
    from .spine_native import F,B
    data=extract(b.pcb,x,y,box,scope,returns=b.framed,keepouts=keepouts)
    cp=subprocess.run([str(exe)],input=data,stdout=subprocess.PIPE,text=True,timeout=max(.1,min(100 if b.spec.get("wings") else 44,deadline-time.monotonic())))
    if cp.returncode in (2,3):
        from ..keyboard_routing.spine_plan import SpineUnavailable
        raise SpineUnavailable('Could not close the local routing channel')
    cp.check_returncode()
    for line in cp.stdout.splitlines():
        net,size,*pts=line.split()
        loc=[(x+float(px),y+float(py),int(face))for px,py,face in zip(pts[::3],pts[1::3],pts[2::3])]
        for a,z in zip(loc,loc[1:]):
            if a[2]!=z[2]:
                assert a[:2]==z[:2]
                b.via(net,a[:2])
            else:b.trace(net,[F,B][a[2]],float(size),a[:2],z[:2])
