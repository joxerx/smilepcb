"""Constrain the inset cells to a separately supplied mechanical drawing."""
from ..keyboard_routing.spine_plan import SpineUnavailable,PITCH
def fit_frame(cfg,frame):
    fields=cfg['layout']['keys']
    x0=min(k['center_mm'][0] for k in fields)
    y0=min(k['center_mm'][1] for k in fields)
    grid=sorted([round(k['center_mm'][0]-x0,6),round(k['center_mm'][1]-y0,6)]for k in fields)
    if grid!=frame['grid']:raise SpineUnavailable('The drawing does not match the switches')
    spec=cfg['spine_plan']
    cuts=[[[round(x+x0,6),round(y+y0,6)] for x,y in a]for a in frame['cuts']]
    xs,ys=zip(*(pt for line in cuts for pt in line))
    l,t,r,d=min(xs),min(ys),max(xs),max(ys)
    cfg['outline']=[[l,t],[r,t],[r,d],[l,d]]
    spec['cuts']=cuts
    a,b=spec['center']
    parts={v['ref']:v for v in cfg['parts']}
    def move(ref,x,y,rot=None):
        obj=parts[ref]
        obj['pcb']=[round(x,6),round(y,6)]
        if rot is not None:obj['rotation']=rot
    for i,line in enumerate(reversed(spec['rows'])):
        k=line[0]
        s=1 if i%2==0 else -1
        x,y=parts['SW'+str(k)]['pcb']
        move('SW'+str(k),x,y,180)
        move('D'+str(k),x-3.26,y-1.34,90)
        move('LED'+str(k),x,y-5.18)
        move('C_LED'+str(k),x+s*4.9,y-5.18+s*.75)
    move('J_UDB',-1,d-b-3.38)
    move('C_LED'+str(spec['local_led'][2]),a-1.62,b+PITCH-1.25)
    parts['C_LED'+str(spec['local_led'][2])]['side']='F.Cu'
    h=d-b-2.95
    for side,chip,parts_ in [
        (-1,'U_RGB',['R_RGB_OUTPUT','R_RGB','C_RGB_BUF','R_RGB_INPUT','R_RGB_OE']),
        (1,'U_RGB_POWER',['C_RGB_IN','R_RGB_ENABLE','C_RGB_CT','C_RGB_BULK','R_RGB_QOD'])]:
        move(chip,side*PITCH,h)
        for i,ref in enumerate(parts_):
            move(ref,side*PITCH+((i%4)-1.5)*1.17,h-2.85-2.23*(i//4))
    # The rail at the edge occupies the normal CT escape. Use the other
    # side behind the SOT-23, between the last data link and the 5 V rail.
    move('C_RGB_CT',PITCH-1.32,h+.95,0)
    parts['C_RGB_CT']['side']='B.Cu'
    cfg['rgb_routing']['driver_position_mm']=[round(a-PITCH-.585,6),round(b+h-2.85,6)]

def draw_frame(b):
    from .spine_native import p,point
    for path in b.spec['cuts']:
        e=p.PCB_SHAPE(b.pcb)
        if len(path)==3:
            e.SetShape(p.SHAPE_T_ARC)
            e.SetArcGeometry(*map(point,path))
        else:
            e.SetShape(p.SHAPE_T_SEGMENT)
            e.SetStart(point(path[0]))
            e.SetEnd(point(path[1]))
        e.SetLayer(p.Edge_Cuts)
        e.SetWidth(50000)
        b.pcb.Add(e)
    b.left_edge=b.border[0][0]+1.65
    b.right_edge=b.border[2][0]-1.05
    b.bottom=b.border[2][1]-.62

def edge_cell(b,line,s,order):
    from .spine_native import F,B,offset,elbow,POWER
    i=str(line[0])
    src=b.pad('SW'+i,2)
    dst=b.pad('D'+i,2)
    b.trace('KEY'+i,B,.2,src,elbow(src,dst,True),dst)
    pad=b.pad('LED'+i,3)
    b.trace(POWER,B,.32,pad,b.pad('C_LED'+i,1))
    v=b.via(POWER,offset(pad,0,s*1.52 if s>0 else -1.15),.60)
    b.trace(POWER,B,.32,pad,v)
    b.trace(POWER,F,.35,v,(b.left_edge,v[1]))

def west_nets(b):
    nets=set()
    for r,line in enumerate(b.rows):
        nets.add('ROW'+str(r))
        nets.update([b.pcb.FindFootprintByReference('LED'+str(line[0])).FindPadByNumber(str(i)).GetNetname() for i in [2,4]])
    return nets

def power_entry(b):
    from .spine_native import F,B,offset,POWER
    out=b.pad('U_RGB_POWER',6)
    b.trace(POWER,F,.40,out,offset(out,1),offset(out,1.35,.35),(out[0]+1.35,b.bottom))
    left=b.pad('R_RGB_OUTPUT',1)
    rail=b.bottom-.64
    end=b.via('RGB_0',(PITCH+2.55,rail-.50))
    b.trace('RGB_0',F,.18,left,offset(left,-1.05),offset(left,-1.05-(rail-left[1]),rail-left[1]),
            (end[0]+.5,rail),end)
