"""Top-edge module on a single PCB with two straight switch banks."""
from ..keyboard_routing.spine_plan import PITCH, SpineUnavailable
from ..stm32.spine_cells import place_field
from .profile import ADDR, PINS, LED_IO


def plan(layout, origin):
    ranks = {}
    for key in layout['keys']:
        if key.get('angle_deg') or tuple(key['size_u']) != (1, 1):
            raise SpineUnavailable('The module spine profile needs straight 1u banks')
        ranks.setdefault(key['center_mm'][1], []).append(key)
    rows = [sorted(ranks[y], key=lambda k:k['center_mm'][0]) for y in sorted(ranks)]
    if not 3 <= len(rows) <= 8:
        raise SpineUnavailable('Expected 3..8 ranks for the module and row decoder')
    axes = [k['center_mm'][0] for k in rows[0]]
    split = sum(x < origin[0] for x in axes)
    if not (1 <= split <= 6 and 1 <= len(axes)-split <= 6):
        raise SpineUnavailable('Each side needs between one and six sense pins')
    if min(abs(x-origin[0]) for x in axes) < 20 + PITCH/2:
        raise SpineUnavailable('Insufficient space for module and parallel fanout')
    for r, line in enumerate(rows):
        if ([k['center_mm'][0] for k in line] != axes or
                abs(line[0]['center_mm'][1]-(r+.5)*PITCH) > .001):
            raise SpineUnavailable('Module requires aligned banks with standard row pitch')
        for c, k in enumerate(line):
            k['matrix'] = [r, c]
    # At either header the first GPIO from the USB end runs to the far column.
    led = dict(LED_IO, rgb_data='GP6')
    spare = set(ADDR + list(led.values()))
    def bank(pins):
        return [v for v in pins if v.startswith('GP') and v not in spare]
    pins = bank(PINS[:12])[:split] + bank(reversed(PINS[12:]))[:len(axes)-split][::-1]
    if len(set(pins)) != len(axes):
        raise SpineUnavailable('Not enough independent column pins')
    ids = [[k['id'] for k in line] for line in rows]
    layout.update(rows=len(rows), cols=len(axes),
        rgb_order=[i for r,line in enumerate(reversed(ids)) for i in (line[::-1] if r%2 else line)],
        gpio=dict(rows=['Y'+str(i) for i in range(len(rows))],cols=pins,address=ADDR,**led))
    return dict(center=origin, rows=ids, top_module=True, split=split)


# Positioned between adjacent rear-side ranks, relative to the module USB edge.
SUPPORT = {
    'U_RGB_POWER':(6,25),'C_RGB_CT':(2,25),'C_RGB_IN':(7,22),
    'R_RGB_ENABLE':(10,25),'C_RGB_BULK':(3,21.5),'R_RGB_QOD':(3,28.5),
    'U_RGB':(-6,25),'C_RGB_BUF':(-9,22),'R_RGB_OE':(-2.5,22),
    'R_RGB_INPUT':(-2,25),'R_RGB':(-10,25),'R_RGB_OUTPUT':(-10,28),
}


def cells(layout, parts):
    by_ref = {q['ref']:q for q in parts}
    def place(ref,x,y,rotation,side):
        q = by_ref[ref]
        q.update(pcb=[round(x,6),round(y,6)],rotation=rotation,side=side+'.Cu')
        if ref.startswith('C_LED'):
            q['footprint'] = q['footprint'].replace('0603_1608','0402_1005')
    place_field(layout,by_ref,place)
