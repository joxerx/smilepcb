"""Footprint-relative cells for the reverse-mounted, switched RGB keyboard."""
from ..keyboard_model import design
from ..keyboard_routing.spine_plan import plan

# Local footprint poses in the STM32 package frame (mm, degrees, PCB side).
# The two collector mouths are left vacant. Switched LED power and logic sit
# opposite the USB connector so no matrix line needs to traverse those parts.
CORE = {
    'U_MCU': (0,0,90,'B'), 'J_UDB': (-1,8.85,0,'B'),
    'U_REG': (7.05,6.20,0,'B'), 'C_IN': (7.25,4.0,0,'B'),
    'C_OUT': (3.92,5.55,90,'B'), 'C_BULK': (6,8.75,0,'B'),
    'C_VDD1': (-4.7,-4.29,0,'B'), 'C_VDD2': (5.82,2.27,-90,'B'),
    'C_VDDA': (1.35,-7.75,-90,'B'), 'C_IO2': (-4.45,5.3,0,'B'),
    'C_VDDA_BULK': (2.65,-7.75,-90,'B'), 'C_IO2_BULK': (-4.2,3.38,180,'F'),
    'C_NRST': (.05,-7.75,-90,'B'), 'C_VBAT': (-4.6,-3.35,0,'F'),
    'R_NRST': (.15,-4,90,'F'), 'R_BOOT': (-4.1,-.75,180,'F'),
    'TP1': (-8.5,.15,0,'F'), 'TP2': (-8.5,2.25,0,'F'),
    'TP3': (1.9,-4.6,0,'F'), 'TP4': (-8.5,-1.95,0,'F'),
    'TP5': (-8.5,-4.05,0,'F'), 'TP6': (-5,1.35,0,'F'),
    'U_RGB_POWER': (4.85,7.1,0,'F'), 'U_RGB': (-4.45,7.1,180,'F'),
    'C_RGB_BULK': (7.4,5.3,90,'F'), 'C_RGB_IN': (2,7.85,-90,'F'),
    'C_RGB_CT': (7.53,7.8,90,'F'), 'C_RGB_BUF': (-1.6,7.8,90,'F'),
    'R_RGB_ENABLE': (3.65,4.7,0,'F'), 'R_RGB_QOD': (5.6,9.6,0,'F'),
    'R_RGB_OE': (-5,4.7,0,'F'), 'R_RGB_INPUT': (-2.4,4.7,0,'F'),
    'R_RGB': (-7.52,7.95,180,'F'), 'R_RGB_OUTPUT': (-7.52,6.45,0,'F')
}


def place_field(ordered, by_ref, place):
    for k in ordered['keys']:
        x,y = k['center_mm']
        i = str(k['id'])
        if k['size_u'][0]==3:
            by_ref['STAB'+i]['rotation']=0
        forward = (ordered['rows']-1-k['matrix'][0])%2 == 0
        sign = 1 if forward else -1
        place('D'+i,x+3.26,y+1.34,-90,'B')
        by_ref['D'+i].update(footprint='Diode_SMD:D_SOD-323',value='1N4148WS')
        place('LED'+i,x,y+5.18,180 if forward else 0,'B')
        place('C_LED'+i,x+sign*4.9,y+5.18+sign*.75,180 if forward else 0,'B')


def compose(layout, *, inset_bay=False):
    if inset_bay:
        from .inset import split_plan, split_parts
        ordered, spec = split_plan(layout)
    else:
        ordered, spec = plan(layout)
    cfg = design(ordered,controller_origin_mm=spec['center'],spines=True)
    by_ref = {q['ref']: q for q in cfg['parts']}
    def place(ref,x,y,rotation,side):
        q = by_ref[ref]
        q.update(pcb=[round(x,6),round(y,6)],rotation=rotation,side=side+'.Cu')
        if inset_bay and ref in ('C_BULK', 'C_IO2_BULK'):
            return  # Keep the 4.7 uF reservoirs in 0603 inside the MCU channel.
        if q['footprint'].startswith(('Capacitor_SMD:', 'Resistor_SMD:')):
            q['footprint'] = q['footprint'].replace('0603_1608','0402_1005')
    for ref,pose in CORE.items():
        place(ref,*pose)
    place_field(ordered,by_ref,place)
    if inset_bay:
        split_parts(spec,place)
    cfg['spine_plan'] = spec
    cfg['daughterboard']['case_usb_position'] = 'External daughterboard, case placement not qualified'
    cfg['controller_bounds'] = spec.get('bounds',[-9.2,-9.1,9.2,12])
    cfg['rgb_routing']['driver_position_mm'] = [round(a+b,6) for a,b in
                                                zip(spec['center'],by_ref['R_RGB']['pcb'])]
    return cfg
