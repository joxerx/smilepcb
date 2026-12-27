"""SparkFun Pro Micro RP2040 carrier. All distances in mm in top view."""
from copy import deepcopy
import math
import re

from .. import schematic as s
from ..keyboard_layout import resolve_layout
from ..keyboard_model import component_adder, add_rgb_control, add_key_field

PROFILE = 'sparkfun-pro-micro-rp2040-castellated'
MODULE = 'KeyboardParts:SparkFun_ProMicro_RP2040_Castellated'
# J3.12..1, J4.12..1. Counterclockwise from the USB end, component side up.
PINS = ('GP0','GP1','GND','GND','GP2','GP3','GP4','GP5','GP6','GP7','GP8','GP9',
        'GP21','GP23','GP20','GP22','GP26','GP27','GP28','GP29','3V3','RUN','GND','RAW')
WIDTH, HEIGHT, PITCH = 17.78, 33.02, 2.54
NOTCH = (5.7, 7.5)  # half-width, depth to clear both pairs of USB shield stakes
BOUNDS = [-11.4, -.6, 11.4, 51.]
ADDR = ['GP7','GP8','GP9']
LED_IO = dict(rgb_data='GP27', rgb_enable='GP29', rgb_output_enable='GP28')


def land(n):
    index = min(n - 1, 24 - n)
    return ((-1 if n <= 12 else 1) * (WIDTH / 2 + .47), round(3.81 + PITCH * index, 4))


def library(project, symbols):
    # Hand solder from the outside. No stencil on the 24 perimeter contacts.
    body = ['(footprint "SparkFun_ProMicro_RP2040_Castellated" (version 20240108)',
            '(generator "pcbnew") (layer "F.Cu") (attr smd)',
            '(descr "SparkFun Pro Micro RP2040, castellated, USB at top, hand solder")']
    for n in range(1,25):
        x,y = land(n)
        body.append(f'(pad "{n}" smd rect (at {x:.3f} {y}) (size 2.54 1.8) (layers "F.Cu" "F.Mask"))')
    for layer,x,y0,y1 in [('F.Fab',WIDTH/2,0,HEIGHT),('F.CrtYd',11.0,-.25,HEIGHT+.25)]:
        body.append(f'(fp_rect (start {-x} {y0}) (end {x} {y1}) (stroke (width 0.05) (type default)) (fill none) (layer "{layer}"))')
    body.extend(['(fp_circle (center -9.36 1.6) (end -9.01 1.6) (stroke (width 0.16) (type default)) (fill solid) (layer "F.SilkS"))',')'])
    (project/'KeyboardParts.pretty'/(MODULE.split(':')[1]+'.kicad_mod')).write_text('\n'.join(body))
    # Make the pin map visible in the schematic as well as in the assembly data.
    symbol = deepcopy(s.symbol('Connector_Generic:Conn_02x12_Counter_Clockwise'))
    old = symbol[1].split(':')[1]
    symbol[1] = MODULE
    for unit in s.children(symbol,'symbol'):
        unit[1] = unit[1].replace(old,MODULE.split(':')[1])
        for pin in s.children(unit,'pin'):
            n = int(s.one(pin,'number')[1])
            s.one(pin,'name')[1] = PINS[n-1]
            s.one(pin,'at')[1] += -7.62 if n <= 12 else 7.62
        for rect in s.children(unit,'rectangle'):
            if s.one(rect,'start')[1] < 0 and s.one(rect,'end')[1] > 0:
                s.one(rect,'start')[1] -= 7.62
                s.one(rect,'end')[1] += 7.62
            else:
                unit.remove(rect)
    for prop in s.children(symbol,'property'):
        if prop[1] in ('Value','Footprint','Description','Reference'):
            prop[2] = {'Value':MODULE.split(':')[1], 'Footprint':MODULE,
                       'Description':'SparkFun Pro Micro RP2040 module','Reference':'U'}[prop[1]]
    names = s.one(symbol, 'pin_names')
    if names:
        names[:] = [s.S('pin_names'),[s.S('offset'),1.27]]
    symbols[MODULE] = symbol
    lib = project/'KeyboardParts.kicad_sym'
    db = s.read(lib)
    local = deepcopy(symbol)
    local[1] = MODULE.split(':')[1]
    db.append(local)
    s.write(lib,db)


def placement(layout):
    """Fit the entire core and USB throat to an open interval of the rear edge."""
    w,h = layout['size_mm']
    if h < BOUNDS[3]:
        raise ValueError('Insufficient depth for module')
    free = [(12.,w-12.)]
    for key in layout['keys']:
        if 'bounds_u' in key:
            l,t,r,_ = [v*19.05 for v in key['bounds_u']]
        else:
            x,y = key['center_mm']
            dx,dy = [v*9.525 for v in key['size_u']]
            l,t,r = x-dx,y-dy,x+dx
        if t > BOUNDS[3]:
            continue
        lo,hi = l-BOUNDS[2],r-BOUNDS[0]
        free = [span for a,b in free for span in ((a,min(lo,b)),(max(hi,a),b)) if span[1]>span[0]]
    if not free:
        raise ValueError('No unobstructed USB edge for the castellated module')
    return [round(min(((a+b)/2 for a,b in free),key=lambda x:abs(x-w/2)),5), -2.]


def matrix(layout, *, physical_rows=False):
    keys = layout['keys']
    labels = [re.fullmatch(r'\s*(\d+)\s*,\s*(\d+)\s*', k['label']) for k in keys]
    if all(labels):
        pairs = [tuple(map(int,m.groups())) for m in labels]
        if len(set(pairs)) != len(keys):
            raise ValueError('Duplicate KLE matrix coordinates')
    else:
        # A KLE row may span both hands. Keep each half-row together and
        # number columns from the module out, independent of KLE input order.
        center = layout['module_center_x']
        ranks = {}
        for key in keys:
            bank = key['center_mm'][0] > center
            ranks.setdefault((bank,key['matrix'][0]),[]).append(key)
        by_id = {}
        row = 0
        for _,line in sorted(ranks.items()):
            line.sort(key=lambda k:(abs(k['center_mm'][0]-center), k['id']))
            for start in range(0,len(line),8):
                for col,key in enumerate(line[start:start+8]):
                    by_id[key['id']] = row,col
                row += 1
        pairs = [by_id[k['id']] for k in keys]
    rows = max(r for r,c in pairs)+1
    cols = max(c for r,c in pairs)+1
    if cols > 8 or rows > 12 or {r for r,c in pairs} != set(range(rows)):
        raise ValueError('Decoder profile requires up to 12 sense lines and 8 decoded columns')
    if physical_rows:
        if not all(labels):
            raise ValueError('Physical rows require explicit row,column labels')
        from .physical_rows import align_edges
        pairs = align_edges(keys, pairs, layout['module_center_x'])
        cols = max(c for r,c in pairs)+1
    for key, pair in zip(keys,pairs):
        key['matrix'] = list(pair)
    layout.update(rows=rows,cols=cols)
    def center(i):
        points = [k['center_mm'] for k in keys if k['matrix'][0]==i]
        return tuple(sum(a)/len(a) for a in zip(*points))
    # Use the closest header bank, preserving the vertical order on each side.
    x = layout['module_center_x']
    row_ids = sorted(range(rows),key=lambda i:center(i)[0])
    split = min(7,max(rows-5,sum(center(i)[0]<x for i in row_ids)))
    pins = ['']*rows
    for group,bank in [(row_ids[:split],PINS[:9]),(row_ids[split:],reversed(PINS[12:17]))]:
        for idx,gpio in zip(sorted(group,key=lambda i:center(i)[1]),(p for p in bank if p.startswith('GP'))):
            pins[idx] = gpio
    used = pins + ADDR + list(LED_IO.values())
    if not set(used).issubset(PINS) or len(used)!=len(set(used)):
        raise ValueError('Invalid or overlapping edge GPIO')
    layout['gpio'] = dict(rows=pins,cols=['Y'+str(i) for i in range(cols)],address=ADDR,**LED_IO)


def design(text, codes=None, *, rgb=True, physical_rows=False, bottom_smt=True):
    layout,_ = resolve_layout(text, matrix_style='ordered', rgb=rgb)
    layout['profile'] = PROFILE
    origin = placement(layout)
    layout['module_center_x'] = origin[0]
    from .spine_plan import plan, cells, SUPPORT
    if any(k.get('angle_deg') for k in layout['keys']):
        from .wing_plan import plan
        spec = plan(layout,origin,physical_rows=physical_rows)
    elif physical_rows:
        raise ValueError('Physical rows require tilted banks')
    else:
        spec = plan(layout,origin)
    if codes is not None:
        if not isinstance(codes,list) or len(codes)!=len(layout['keys']) or any(not isinstance(c,str) or not re.fullmatch('KC_[A-Z0-9_]{1,32}',c) for c in codes):
            raise ValueError('Expected one KC_ code per key')
        for k,code in zip(layout['keys'],codes):
            k['keycode']=code
    if not rgb:
        if not spec.get('wings'):
            raise ValueError('Direct GPIO scan requires the tilted two-bank v2 profile')
        rows = layout['gpio']['rows']
        # The right header is ordered from the far end towards the USB port.
        # Assign free right pins before left pins in decreasing collector X.
        available = [p for p in (*reversed(PINS[12:]),*PINS[:12])
                     if p.startswith('GP') and p not in rows]
        if len(available) < layout['cols']:
            raise ValueError('Not enough castellated GPIO pins for direct matrix scan')
        layout.update(gpio=dict(rows=rows,cols=available[:layout['cols']]),rgb_order=[])
        spec['direct_scan']=True
    gpio = layout['gpio']
    parts = []
    add = component_adder(parts)
    nets = {'RAW':'VRAW_USB','3V3':'+3V3','GND':'GND'}
    decode_rows = not spec.get('wings')
    sense,drive = ('cols','rows') if decode_rows else ('rows','cols')
    nets.update({v:sense[:-1].upper()+str(i) for i,v in enumerate(gpio[sense])})
    if rgb:
        nets.update({v:'ADDR'+str(i) for i,v in enumerate(ADDR)})
    else:
        nets.pop('RAW')
        nets.pop('3V3')
        nets.update({v:'COL'+str(i) for i,v in enumerate(gpio['cols'])})
    nets.update({v:k.upper() for k,v in gpio.items() if k in LED_IO})
    connections = {str(n):nets.get(pin,'NC_'+pin) for n,pin in enumerate(PINS,1)}
    add('U_MCU',MODULE,MODULE,connections,(0,0),'SparkFun Pro Micro RP2040',
        no_connect=[n for n,v in connections.items() if v.startswith('NC_')])
    nled=brightness=0
    if rgb:
        dec = {'1':'ADDR0','2':'ADDR1','3':'ADDR2','4':'GND','5':'GND','6':'+3V3','8':'GND','16':'+3V3'}
        for i, pin in enumerate([15,14,13,12,11,10,9,7]):
            dec[str(pin)]=(drive[:-1].upper() if i<layout[drive] else 'NC_Y')+str(i)
        add('U_SCAN','74xx:74HC138','Package_SO:TSSOP-16_4.4x5mm_P0.65mm',dec,(0,39),'SN74HC138PW',
            no_connect=[n for n,v in dec.items() if v.startswith('NC_')])
        add('C_SCAN','Device:C','Capacitor_SMD:C_0603_1608Metric',{'1':'+3V3','2':'GND'},(5.5,36.75),'100nF')
        for n,net in enumerate(('VRAW_USB','GND','+3V3'),1):
            add('#FLG'+str(n),'power:PWR_FLAG','',{'1':net},(0,0))
        add_rgb_control(add)
        # Keep each decoder pin on the same side of the collector in X.
        # Flipping to B.Cu reverses X. A half turn restores it and reflects
        # the bypass capacitor along with its supply pin across the centre.
        if bottom_smt:
            center = next(q['pcb'][1] for q in parts if q['ref'] == 'U_SCAN')
            for item in parts:
                if item['ref'] in ('U_SCAN', 'C_SCAN'):
                    x, y = item['pcb']
                    item.update(pcb=[x, 2*center - y], rotation=180, side='B.Cu')
        block = SUPPORT
        for item in parts:
            if item['ref'] in block:
                item.update(pcb=list(block[item['ref']]),side='B.Cu')
                item['nets'] = {pin:'VRAW_USB' if net=='+5V' else net for pin,net in item['nets'].items()}
        nled = len(layout['keys'])
        brightness = math.floor((450-100-2*nled)*255/(60*nled))
        if brightness < 1:
            raise ValueError('Insufficient USB power budget')
        brightness = min(brightness,255)
    qmk,chain = add_key_field(layout,add,parts,origin,True,brightness)
    if spec.get('wings'):
        from .wing_plan import cells as wing_cells
        wing_cells(layout,parts,spec)
    else:
        cells(layout,parts)
    if rgb:
        qmk.pop('matrix_pins')
        qmk['ws2812']={'pin':gpio['rgb_data'],'driver':'vendor'}
    qmk.update(processor='RP2040',bootloader='rp2040',diode_direction='COL2ROW' if decode_rows else 'ROW2COL',
               matrix_size={'rows':layout['rows'],'cols':layout['cols']})
    w,h = layout['size_mm']
    x,y = origin
    a,b = NOTCH
    cfg = dict(schema=1,profile=PROFILE,layout=layout,parts=parts,qmk=qmk,rgb_routing=chain,
                controller_title='RP2040 module / active-low decoder' if rgb else 'RP2040 module / direct matrix',controller_bounds=BOUNDS,
                module_origin=origin,placement_method='free USB edge interval',
                power=dict(brightness_max=brightness,usb_budget_ma=500,allocated_ma=math.ceil(
                    100+nled*(2+60*brightness/255)),hardware_qualified=False),
                plane_nets=['GND'],outline=[[-2,y],[x-a,y],[x-a,y+b],[x+a,y+b],[x+a,y],
                                             [w+2,y],[w+2,h+2],[-2,h+2]])
    cfg['spine_plan'] = spec
    return cfg
