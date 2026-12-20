"""Use two aligned inter-switch channels instead of an extra PCB strip."""
from copy import deepcopy
from pathlib import Path

from ..keyboard_routing.spine_plan import PITCH, LEFT, RIGHT, NORTH, match, SpineUnavailable


def split_plan(layout):
    """Fit the chip and USB connector in consecutive gaps between sockets."""
    ordered = deepcopy(layout)
    count = ordered['cols']
    ranks = ordered['rows']
    if not ordered['rgb'] or ranks not in (3, 4):
        raise SpineUnavailable('The inset template needs three or four RGB ranks')
    lines = [[] for _ in range(ranks)]
    for key in ordered['keys']:
        if key.get('angle_deg') or key['size_u'][1] != 1:
            raise SpineUnavailable('The inset template requires level rows')
        lines[key['matrix'][0]].append(key)
    stations = [PITCH * (i + .5) for i in range(count)]
    for r, line in enumerate(lines):
        line.sort(key=lambda k: k['center_mm'][0])
        units = 0
        for key in line:
            x, y = key['center_mm']
            w = key['size_u'][0]
            if (w != 1 and (w != 2 or r != ranks - 1) or
                    abs(y - PITCH * (r + .5)) > 1e-5 or
                    abs(x - PITCH * (units + w / 2)) > 1e-5):
                raise SpineUnavailable('No regular pitch for the two inset seats')
            units += w
        if units != count:
            raise SpineUnavailable('The inset template needs uninterrupted rows')
        for k, col in zip(line, match([k['center_mm'][0] for k in line], stations)):
            k['matrix'] = [r, col]

    # At the bottom edge a wide key may occupy the nominal connector site.
    # Only use a channel shared by both ranks and reachable by direct GPIO.
    west = (*reversed(LEFT[:5]), 'A15')
    seats = []
    for j, (left, right) in enumerate(zip(lines[-1], lines[-1][1:]), 1):
        if left['size_u'][0] != 1 or right['size_u'][0] != 1:
            continue
        mid = right['matrix'][1]
        east_count = count - mid - 1
        if not (2 <= mid <= len(west) and 1 <= east_count <= 7):
            continue
        seats.append((abs(mid - count / 2), mid, j))
    if not seats:
        raise SpineUnavailable('No shared socket gap accessible from both GPIO banks')
    _, mid, bottom = min(seats)
    rows = [[k['id'] for k in line] for line in lines]
    y0 = lines[-2][mid]['center_mm'][1]
    # When PA6 joins the east bank its diagonal must start just past
    # the GPIO pad and clear the inner LED land by a full track clearance.
    overhang = .32 if count - mid - 1 > 6 else 0
    center = [round(PITCH * mid - overhang, 6), round(y0 + 6.50, 6)]
    east = RIGHT[-max(5, count - mid - 1):]
    ordered['gpio'] = dict(cols=[*reversed(west[:mid]), 'A2', *east[:count-mid-1]],
                           rows=[*NORTH[:ranks-2], NORTH[-1], 'B12'],
                           rgb_data='A10', rgb_output_enable='A9', rgb_enable='A8')
    ordered['rgb_order'] = [k for i,row in enumerate(reversed(rows))
                            for k in (row[::-1] if i%2 else row)]
    # Keep the outer lane above the drilled stabilizer lands of wide keys.
    lanes = max(mid, count-mid-1)
    pitch = min(.52, 2.94 / (lanes - 1))
    banks = []
    for s, cols in [(-1,range(mid-1,-1,-1)), (1,range(mid+1,count))]:
        for lane,c in enumerate(cols):
            banks.append(dict(column=c,side=s,index=lane,aux=False,y=round(y0+7.13+pitch*lane,6)))
    spec = dict(inset=True, center=center, middle=mid, banks=banks, rows=rows,
                taps=[row[mid-1] for row in rows[:-1]], pitch=pitch, east_pitch=pitch,
                local_led=rows[-2][mid-1:mid+1]+rows[-1][bottom-1:bottom+1],
                bounds=[-15,-18,18,26])
    return ordered, spec


def split_parts(spec,place):
    # All origins below are relative to the socket channel and the upper rank.
    h=6.50
    gap=PITCH*spec['middle']-spec['center'][0]
    def cell(ref,x,y,rot=0,face='F'):place(ref,x,y-h,rot,face)
    cell('U_MCU',0,h,90,'B')
    cell('J_UDB',-1,PITCH+8.1,0,'B')
    cell('C_VDD1',-1.42,3.8,90)
    cell('C_VDDA',.31,3.8,-90)
    cell('C_IO2',-1.55,9.6,90)
    cell('C_VDD2',1.55,9.6,90)
    cell('C_VBAT',-1.55,6.1,90)
    cell('R_BOOT',-1.55,1.5,90)
    cell('R_NRST',1.5,1.5,90)
    cell('C_NRST',1.55,6.37,90)
    cell('U_REG',gap+9.25,9.55,180)
    cell('C_IN',gap+12.1,9.55,90)
    cell('C_OUT',gap+6.55,9.55,90)
    # Reverse side of the LQFP. Keep each supply group by its own pin.
    cell('C_VDDA_BULK',1.87,4.05,-90)
    cell('C_BULK',-3.68,7.99,180)
    cell('C_IO2_BULK',-4.25,9.7,180)
    for i in range(6):cell('TP'+str(i+1),gap+(i-5)*2.06-2.12,-9.5)
    v=PITCH+8.94
    for ref,x,y,rot in [('U_RGB_POWER',5,0,0),('C_RGB_IN',2.4,0,-90),
                         ('C_RGB_BULK',8.85,0,-90),('C_RGB_CT',7.68,.47,90),
                         ('R_RGB_QOD',10.1,0,90),('R_RGB_ENABLE',1.05,0,90),
                         ('U_RGB',-5,0,180),('C_RGB_BUF',-2.4,0,90),
                         ('R_RGB_OE',-7.55,0,90),('R_RGB_INPUT',-1.1,0,90),
                         ('R_RGB',-8.85,0,90),('R_RGB_OUTPUT',-10.15,0,90)]:
        cell(ref,x,v+y,rot)
    left,right=spec['local_led'][:2]
    place('C_LED'+str(right),spec['center'][0]+3.6,spec['center'][1]+3.2,90,'F')
    place('C_LED'+str(spec['local_led'][2]),spec['center'][0]+gap-5.31,spec['center'][1]-h+PITCH+5.45,-90,'B')

def taps(b,stations):
    from ..native_worker import p
    B = p.B_Cu
    for l in b.spec['banks']:
        s=l['side']
        n='COL'+str(l['column'])
        pin=b.pin[n]
        t=b.via(n,(stations[l['column']],l['y']))
        # Compact early launches if an upper GPIO sits next to a reverse LED.
        shoulder = 4.96 if s > 0 and b.spec['pitch'] < .5 else 5.31
        a=b.x+s*shoulder,pin[1]
        z=a[0]+s*(t[1]-a[1]),t[1]
        b.trace(n,B,.17,pin,a,z,t)
        b.bank_pitch[s]=b.spec['pitch']

def links(b):
    from .spine_native import F,B,offset,elbow
    for net,i in [('USB_DM',2),('USB_DP',3)]:
        a=b.pin[net]
        z=b.pad('J_UDB',i)
        b.trace(net,B,.18,a,(a[0],z[1]-1.45),(z[0],z[1]-1.2),z)

    for r,line in enumerate(b.rows[:-2]):
        net='ROW'+str(r)
        x=b.x-.27-r*.75
        tap=b.via(net,(x,b.pad('D'+str(line[1] if b.framed else line[0]),1)[1]))
        land=b.via(net,(x,b.y-6.40))
        b.trace(net,F,.18,tap,land)
        b.trace(net,B,.17,land,elbow(land,b.pin[net],True),b.pin[net])
    # Feed the rank beside the MCU on the narrow ledge below the MX locating pegs.
    line=b.rows[-2]
    west,east=b.spec['local_led'][:2]
    src=b.pad('D'+str(west),1)
    dst=b.pad('D'+str(east),1)
    n='ROW'+str(len(b.rows)-2)
    height=b.y-5.25
    lead=src[1]-height
    pin=b.pin[n]
    b.trace(n,B,.16,src,(src[0]+lead,height),(b.x-2.95,height),
            (b.x-1.10,height-1.85),(b.x+.10,height-1.85),(b.x+1.95,height),
            (b.x+5.23,height),(b.x+5.23+lead,dst[1]),dst)
    b.trace(n,B,.16,pin,(pin[0],height-.70))
    # A short crossing beside the connector keeps the USB pair on the back.
    line=b.rows[-1]
    west,east=b.spec['local_led'][2:]
    src=b.pad('D'+str(west),1)
    dst=b.pad('D'+str(east),1)
    n='ROW'+str(len(b.rows)-1)
    left=b.via(n,offset(src,1.05))
    right=b.via(n,(b.x+5.85,dst[1]))
    b.trace(n,B,.18,src,left)
    b.trace(n,B,.18,right,dst)
    b.trace(n,F,.18,left,right)


def power(b):
    from .spine_native import F,B,offset,elbow,POWER
    # Feed the lower rank from both ends of the perimeter conductor.
    for i,k in enumerate(b.spec['local_led']):
        sign=-1 if i<2 else 1
        led='LED'+str(k)
        cap='C_LED'+str(k)
        a=b.pad(led,3)
        port=offset(a,0,1.72 if sign==1 else -1.36)
        b.trace(POWER,B,.32,a,port)
        if i!=1 and not (b.framed and i==2):
            b.trace(POWER,B,.32,a,b.pad(cap,1))
        if i in (0,3):
            p=b.pad(cap,2)
            b.trace('GND',B,.24,p,b.via('GND',offset(p,sign*.96)))
    # Keep the high-impedance timing pin next to its capacitor. Only
    # the supply end of the capacitor joins the unrestricted VIN rail.
    timing=b.pad('U_RGB_POWER',4)
    ct=b.pad('C_RGB_CT',1)
    if b.framed:
        port=b.via('RGB_CT',offset(timing,-1.1375))
        b.trace('RGB_CT',F,.18,timing,port)
        b.trace('RGB_CT',B,.18,port,ct)
        from .frame import power_entry
        power_entry(b)
    else:
        b.trace('RGB_CT',F,.18,timing,elbow(timing,ct),ct)
        ordinary_entry(b)
    supplies(b)

def ordinary_entry(b):
    from .spine_native import F,B,offset,POWER
    out=b.pad('U_RGB_POWER',6)
    b.trace(POWER,F,.42,out,offset(out,.75),offset(out,1.30,-.55),offset(out,4.52,-.55),offset(out,5.6,.53),(out[0]+5.6,b.H+1.35))
    # Start data on the outside of the main collectors.
    led=b.pad('LED'+str(b.rows[-1][0]),2)
    via=b.via('RGB_0',offset(led,-4.75))
    b.trace('RGB_0',B,.18,via,led)
    left=b.pad('R_RGB_OUTPUT',1)
    target=offset(left,-1.05)
    b.trace('RGB_0',F,.18,left,*b.around(target,(via[0]+1.3,left[1]),.18,inboard=True),(via[0],left[1]-1.3),via)
def supplies(b):
    from .spine_native import B
    for pin,x,y in [(1,-2.75,-2.6),(9,1.25,-2.8),(24,2.78,2.75),(36,-2.75,2.73)]:
        src=b.at(-2.75,-3.35) if pin==1 else b.pad('U_MCU',pin)
        b.trace('+3V3',B,.23,src,b.via('+3V3',b.at(x,y)))
    a=b.pad('U_MCU',1)
    b.trace('+3V3',B,.25,a,b.at(-2.75,-3.35),b.at(-3.35,-2.75),b.pad('U_MCU',48))

def finish(b,deadline):
    from .channel_solver import solve
    solve(b,Path(b.channel_solver),deadline)
