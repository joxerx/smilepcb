"""Adapt the native v2 rank router to the castellated top-edge module."""
import json
import math
from pathlib import Path
import subprocess
import sys
import time

from ..keyboard_native import validate, pad_gaps, p
from ..keyboard_routing.safety import prepare_added_via
from ..keyboard_routing.spine_plan import fit_parallel_lanes, SpineUnavailable
from ..stm32 import channel_solver
from ..stm32.spine_native import Spines, F, B
from .profile import NOTCH


class ModuleSpines(Spines):
    def columns(self):
        split = self.spec['split']
        banks = [(-1,range(split)),(1,range(len(self.rows[0])-1,split-1,-1))]
        for side, columns in banks:
            # Follow the physical GPIO order. At each bend the diagonal is
            # offset by the same normal distance as the straight sections.
            y0, pitch = fit_parallel_lanes(self.y+.95,.48,.36,
                [(self.y+.6,1.9)]*len(columns))
            self.bank_pitch[side] = pitch
            for i, c in enumerate(columns):
                net = 'COL'+str(c)
                pads = [self.pad('SW'+str(row[c]),1) for row in self.rows]
                self.column_spine(c,pads)
                pin = self.pin[net]
                x = self.x + side*(14+i*pitch)
                y = y0+i*pitch
                dx = 1.15 + i*pitch*(2-math.sqrt(2))
                tx, ty = pads[0]
                if (tx-x)*side < dx+1 or y+dx > pin[1]-1.1:
                    raise SpineUnavailable('The lane turn does not fit the free header interval')
                self.trace(net,F,.18,pin,(x-side*1.1,pin[1]),(x,pin[1]-1.1),
                           (x,y+dx),(x+side*dx,y),(tx-side*1,y),(tx,y+1),pads[0])

    def feeders(self):
        # Extend distant row pickups into the local controller window. A
        # lower output lands nearer the package, keeping the bundle nested.
        tail = [r for r,row in enumerate(self.rows)
                if self.pad('D'+str(row[0]),1)[1] > 44]
        for j,r in enumerate(tail):
            net = 'ROW'+str(r)
            y = self.pad('D'+str(self.rows[r][0]),1)[1]
            x = self.x + 5.0 + .6*(len(tail)-1-j)
            self.via(net,(x,y))
            self.trace(net,F,.2,(x,y),(x,43))
        # Follow the bottom power rail from the input LED to the free
        # corridor between the module and the innermost switch column.
        din = self.pad('LED'+str(self.rows[-1][0]),2)
        q = self.via('RGB_0',(din[0]-3.2,din[1]))
        self.trace('RGB_0',B,.18,q,din)
        y = self.H+.15
        x = self.x-14
        self.trace('RGB_0',F,.18,q,(q[0],y-1.25),(q[0]+1.25,y),
                   (x-2,y),(x,y-2),(x,32))

    def draw(self):
        self.ranks()
        self.columns()
        self.feeders()
        self.power_return()

    def power_return(self):
        # The load switch return is boxed in by VIN, EN and the module
        # lands. Reserve its via between the SOT-23 pad banks before routing.
        g = self.pad('U_RGB_POWER',2)
        qod = self.pad('U_RGB_POWER',5)
        ground = self.via('GND',((g[0]+qod[0])/2,g[1]))
        self.trace('GND',B,.24,ground,g,self.pad('R_RGB_ENABLE',2))

    def supports(self,deadline):
        a,b = NOTCH
        channel_solver.wire(self,self.channel_solver,deadline,self.x,0,
                            (-19.,0.,19.,45.),keepouts=[(-a,self.y,a,self.y+b)])


def run(project,place_only=False):
    out = project.parent
    request = json.loads((out/'create.json').read_text())
    request['cfg'] = json.loads((project/'.smilepcb-keyboard.json').read_text())
    router = ModuleSpines
    if request['cfg']['spine_plan'].get('wings'):
        from .wing_native import WingSpines
        router = WingSpines
    b = router(project,request)
    pcb = project/'keyboard.kicad_pcb'
    if not place_only:
        b.channel_solver = out/'channel-solver'
        src = Path(channel_solver.__file__).with_name('channel.cpp')
        subprocess.run(['c++','-std=c++17','-O3',str(src),'-o',str(b.channel_solver)],
                       check=True,timeout=60)
        b.draw()
        b.supports(time.monotonic()+(105 if b.spec.get("wings") else 60))
        b.pour()
        b.stitch()
        for t in b.pcb.GetTracks():
            if isinstance(t,p.PCB_VIA):
                prepare_added_via(t)
    if not p.SaveBoard(str(pcb),b.pcb):
        raise OSError('Failed to write the module PCB')
    saved = p.LoadBoard(str(pcb))
    validate(saved,dict(board=str(pcb)))
    vias = [t for t in saved.GetTracks() if isinstance(t,p.PCB_VIA)]
    details = dict(engine='spine-first',fallback=False,placed_only=place_only,
        layers=saved.GetCopperLayerCount(),via_count=len(vias),bank_pitch_mm=b.bank_pitch,
        column_vias=sum(t.GetNetname().startswith('COL') for t in vias),
        module_origin=b.spec['center'],ranks=len(b.rows),columns=request['cfg']['layout']['cols'],
        pad_gaps=pad_gaps(saved))
    if hasattr(b, 'collector_margin'):
        details['column_contour_mm'] = b.collector_margin
    (out/'selection.json').write_text(json.dumps(details,indent=2)+'\n')
    print(details,flush=True)


if __name__ == '__main__':
    target = Path(sys.argv[1])
    try:
        run(target, '--place-only' in sys.argv[2:])
    except SpineUnavailable as error:
        # Report only genuine geometry rejections to the parent. A crash or
        # timeout still propagates through the process return code.
        (target.parent/'selection.json').write_text(json.dumps({'unavailable': str(error)}))
