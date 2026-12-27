"""Generate PCB copper from rank and pin-bank plans in the KiCad process."""
from pathlib import Path
import math
import sys
import time
import json

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from smilepcb.keyboard_native import populate_board, verify_usb_pair, p
from smilepcb.keyboard_process import apply_native_rules, COMPACT_VIAS
from smilepcb.keyboard_routing.spine_plan import LANE, PITCH, SpineUnavailable, bank_offset, fit_parallel_lanes, led_floor

F, B = p.F_Cu, p.B_Cu
POWER = '+5V_RGB'


def point(a):
    return p.VECTOR2I(*(round(x*1e6) for x in a))


def mm(v):
    return v.x/1e6, v.y/1e6


def offset(q,x=0,y=0):
    return q[0]+x,q[1]+y


def elbow(a,b,first=False):
    x,y = b[0]-a[0], b[1]-a[1]
    d = min(abs(x),abs(y))
    dx,dy = math.copysign(d,x),math.copysign(d,y)
    return offset(a,dx,dy) if first else offset(b,-dx,-dy)


class Geometry:
    @staticmethod
    def accepts_path(path):
        return all(a==x or b==y or abs(a-x)==abs(b-y) for (a,b),(x,y) in zip(path,path[1:]))


class InsetReturns(Geometry):
    via_angle_step = 45


class Spines:
    def __init__(self,project,request):
        cfg = request['cfg']
        spec = cfg['spine_plan']
        self.spec = spec
        self.inset = spec.get("inset",False)
        self.x,self.y = spec['center']
        self.rows = spec['rows']
        self.keys = {q['id']:q for q in cfg['layout']['keys']}
        self.pcb = b = populate_board(project,cfg,spec['center'],request)
        b.SetCopperLayerCount(2)
        apply_native_rules(b, COMPACT_VIAS)
        self.irregular = set()
        self.pads = {}
        self.holes = []
        self.led_limits = []
        self.bank_pitch = {}
        self.back_offset = .30 if spec.get('east_pitch', LANE) < LANE else .32
        rules = b.GetDesignSettings()
        self.copper_gap = rules.m_MinClearance/1e6
        self.edge_gap = rules.m_CopperEdgeClearance/1e6
        self.hole_gap = rules.m_HoleClearance/1e6
        self.pin = {}
        self.chain = {}
        for f in b.GetFootprints():
            ref = f.GetReference()
            if ref.startswith('LED'):
                edges = [e.GetBoundingBox() for e in f.GraphicalItems()
                         if e.GetLayer()==p.Edge_Cuts]
                if edges:
                    self.led_limits.append((min(e.GetLeft() for e in edges)/1e6,
                                            max(e.GetRight() for e in edges)/1e6,
                                            max(e.GetBottom() for e in edges)/1e6 + self.edge_gap, True))
                for pad in f.Pads():
                    box = pad.GetBoundingBox()
                    self.led_limits.append((box.GetLeft()/1e6, box.GetRight()/1e6,
                                            box.GetBottom()/1e6 + self.copper_gap, False))
            for pad in f.Pads():
                a = mm(pad.GetPosition())
                i = pad.GetNumber()
                if ref.startswith('STAB'):
                    self.holes.append((a,pad.GetSize().x/2e6))
                if not i:
                    continue
                if (ref,i) not in self.pads or pad.GetDrillSize().x:
                    self.pads[ref,i] = a
                if ref=='U_MCU':
                    self.pin[pad.GetNetname()] = a
                if ref.startswith('LED') and i=='4':
                    self.chain[int(ref[3:])] = pad.GetNetname()
        # Only the row above the controller can obstruct the landings.
        self.led_limits = [e for e in self.led_limits if self.y-PITCH < e[2] < self.y]
        self.W,self.H = cfg['layout']['size_mm']
        self.split_edge = any(key['size_u'][1]>1 for key in self.keys.values())
        self.right_edge = self.W+(1.36 if self.split_edge else .95)
        self.border = cfg['outline']
        self.framed = 'cuts' in spec
        if self.framed:
            from smilepcb.stm32.frame import draw_frame
            draw_frame(self)
            return
        self.left_edge = -.95
        self.bottom = self.H+1.35
        for a,z in zip(self.border,self.border[1:]+self.border[:1]):
            e = p.PCB_SHAPE(b)
            e.SetShape(p.SHAPE_T_SEGMENT)
            e.SetLayer(p.Edge_Cuts)
            e.SetStart(point(a))
            e.SetEnd(point(z))
            e.SetWidth(50000)
            b.Add(e)

    def pad(self,ref,i):
        return self.pads[ref,str(i)]

    def at(self,x,y):
        return self.x+x,self.y+y

    def trace(self,net,face,width,*path):
        for a,z in zip(path,path[1:]):
            u,v = point(a),point(z)
            if u==v:
                continue
            dx,dy = abs(u.x-v.x),abs(u.y-v.y)
            if min(dx,dy,abs(dx-dy))>1 and not self.local_angle(u,v):
                raise ValueError(f'Non-octilinear segment {net} {a} {z}')
            tr = p.PCB_TRACK(self.pcb)
            tr.SetLayer(face)
            tr.SetWidth(round(width*1e6))
            tr.SetNet(self.pcb.FindNet(net))
            tr.SetStart(u)
            tr.SetEnd(v)
            self.pcb.Add(tr)

    def local_angle(self,u,v):
        return False

    def via(self,net,pt,size=.5):
        v = p.PCB_VIA(self.pcb)
        v.SetPosition(point(pt))
        v.SetLayerPair(F,B)
        v.SetDrill(200000)
        v.SetWidth(round(size*1e6))
        v.SetNet(self.pcb.FindNet(net))
        self.pcb.Add(v)
        return pt

    def around(self,start,end,width,parallel=(),*,inboard=False):
        """Chamfer the common run around physical stabilizer apertures."""
        x,y = start
        right = end[0]
        if x>right:
            return self.around(end,start,width,parallel,inboard=inboard)[::-1]
        taps = []
        for (u,v),radius in sorted(self.holes):
            if parallel and self.spec.get('east_pitch',LANE) < LANE and x<u<right:
                # The full set of crossing lanes shares a pair of mitres.
                lanes = sorted(h for i,j,h in parallel if i<u<j)
                if y not in lanes:continue
                gap = radius+width/2+.28
                step = self.spec['east_pitch']
                best = None
                for cut in range(len(lanes)+1):
                    alt = [min(h,v-gap-step*(cut-j-1)) if j<cut else max(h,v+gap+step*(j-cut))
                           for j,h in enumerate(lanes)]
                    score = sum((h-m)**2 for h,m in zip(lanes,alt))
                    score += 1e4*sum(max(0,m-(self.y-5.31))**2 for m in alt)
                    if best is None or score<best[0]:best = score,cut,alt
                _,cut,alt = best
                j = lanes.index(y)
                top = alt[j]
                if abs(top-y)<.00001:continue
                extra = (cut-j-1 if j<cut else j-cut)*step
                shoulder = radius*.65+extra*(math.sqrt(2)-1)
                d = abs(y-top)
                taps.extend([(u-shoulder-d,y),(u-shoulder,top),
                             (u+shoulder,top),(u+shoulder+d,y)])
                continue
            if not x<u<right or abs(y-v)>radius+width/2+.28:
                continue
            top = v+math.copysign(radius+width/2+.28,-1 if inboard else y-v)
            if abs(y-top)<.001:
                continue
            # Shared mitres are spaced along the diagonal normal as well.
            peers = [h for x0,x1,h in parallel if x0<u<x1 and (h-v)*(y-v)>0]
            extra = abs(y-v) - min([abs(y-v)] + [abs(h-v) for h in peers])
            top += math.copysign(extra,y-v)
            d = abs(y-top)
            shoulder = radius*.65+extra*(math.sqrt(2)-1)
            taps.extend([(u-shoulder-d,y),(u-shoulder,top),
                         (u+shoulder,top),(u+shoulder+d,y)])
        return [start,*taps,end]

    def cross_rank(self, a, b, axis, width, *, supply=False):
        """Pass data inboard and the LED rail outboard of stabilizer holes."""
        if not self.inset or not self.holes:
            return self.transition(a,b,axis)
        if supply:
            path = [a]
            for (x,y), radius in sorted(self.holes):
                gap = radius + width / 2 + .28
                if a[0] < x < b[0] and abs(a[1]-y) < gap:
                    shoulder = .65 * radius
                    level = y + gap
                    length = level - a[1]
                    path.extend([(x-shoulder-length,a[1]),(x-shoulder,level),
                                 (x+shoulder,level),(x+shoulder+length,a[1])])
            return [*path,b]
        if a[1] == b[1]:
            return self.around(a,b,width)
        # Keep the diagonal off the drill and the mitres of the horizontal leg.
        half = abs(a[1]-b[1])/2
        for (x,y), radius in self.holes:
            if a[0]<x<b[0] and min(abs(a[1]-y),abs(b[1]-y)) < radius+width/2+.28:
                pad = half + radius + width/2 + .35
                if abs(axis-x)<pad:
                    axis=x+math.copysign(pad,axis-x)
        left=(axis-half,a[1])
        right=(axis+half,b[1])
        return [*self.around(a,left,width),*self.around(right,b,width)]

    def cell(self,k,sign):
        i = str(k)
        led,cap = 'LED'+i,'C_LED'+i
        a,b = self.pad('SW'+i,2),self.pad('D'+i,2)
        self.trace('KEY'+i,B,.2,a,elbow(a,b,True),b)
        if self.inset and k in self.spec['local_led']:
            return offset(self.pad(led,3),0,1.72 if sign==1 else -1.36)
        a = self.pad(led,3)
        tap = offset(a,0,1.72 if sign==1 else -1.36)
        self.trace(POWER,B,.32,a,self.pad(cap,1))
        self.trace(POWER,B,.32,a,tap)
        for ref,j,dx in [(cap,2,.96),(led,1,-2.065)]:
            q = self.pad(ref,j)
            self.trace('GND',B,.24,q,self.via('GND',offset(q,sign*dx)))
        return tap

    def turn_cell(self,key,lower,upper,row):
        # A two-unit return key sits half a pitch below its logical row.
        # Both arcs of the chain pass outside the reverse LED opening.
        x,y = self.keys[key]['center_mm']
        def at(u,v):
            return x+u,y+v
        def led(k,pin):
            return self.pad('LED'+str(k),pin)
        tail = self.pad('D'+str(key),1)
        source = self.pad('D'+str(upper),1)
        t = at(-5.4,2.39)
        self.trace(row,B,.2,source,elbow(source,t),t,tail)
        src,dest = led(key,4),led(upper,2)
        q = at(-14.85,-5.095)
        self.trace(self.chain[key],B,.18,dest,elbow(dest,q),q,at(-11.0,-1.245),
                   at(-11.0,4.93),at(-10,5.93),src)
        source = led(lower,4)
        self.trace(self.chain[lower],B,.18,source,at(-4.4,13.955),at(-2.2,11.755),
                   at(4.5,11.755),at(6.10,10.155),at(6.10,5.43),at(5.10,4.43),led(key,2))

    @staticmethod
    def transition(a,b,axis):
        # A staircase shared by the row, supply bus and LED data.
        dy=abs(b[1]-a[1])
        if dy<1e-6:return a,b
        return a,(axis-dy/2,a[1]),(axis+dy/2,b[1]),b

    def ranks(self):
        def led(k,pin):
            return self.pad('LED'+str(k),pin)
        def diode(k):
            return self.pad('D'+str(k),1)
        ends = []
        previous = None
        for order,line in enumerate(reversed(self.rows)):
            r = len(self.rows)-1-order
            s = 1 if order%2==0 else -1
            row = 'ROW'+str(r)
            if self.framed:
                from smilepcb.stm32.frame import edge_cell
                edge_cell(self,line,s,order)
                line = line[1:]
            tall = [i for i in line if self.keys[i]['size_u'][1] > 1]
            taps = {i:self.cell(i,s) for i in line}
            if tall:
                if tall != [line[-1]] or s>0 or len(line)<2:
                    raise SpineUnavailable('Double-height cell requires a free return on the outside')
                key = tall[0]
                tap = self.via(POWER,taps[key])
                self.trace(POWER,F,.35,tap,(self.right_edge,tap[1]))
                self.turn_cell(key,previous,line[-2],row)
                line = line[:-1]
                previous = None
            width = .44 if s==1 else .36
            for i,j in zip(line,line[1:]):
                if self.inset:
                    if j in self.spec['local_led'][1::2]:
                        continue
                    axis = (self.keys[i]['center_mm'][0]+self.keys[j]['center_mm'][0])/2
                    self.trace(row,B,.20,*self.transition(diode(i),diode(j),axis))
                    # Keep the normal gap around a row tap through 45 degree bends.
                    extra=(math.sqrt(2)-1)*abs(taps[i][1]-diode(i)[1])
                    shift=math.copysign(extra,taps[i][1]-taps[j][1]) if s<0 else 0
                    self.trace(POWER,B,width,*self.cross_rank(taps[i],taps[j],axis+shift,width,supply=True))
                    a,b = (led(i,4),led(j,2)) if s>0 else (led(i,2),led(j,4))
                    self.trace(self.chain[i if s>0 else j],B,.18,*self.cross_rank(a,b,axis,.18))
                    continue
                if not order and not self.spec.get("top_module") and diode(i)[0]<self.x<diode(j)[0]:
                    self.cross_controller(i,j)
                    continue
                self.trace(row,B,.20,diode(i),diode(j))
                self.trace(POWER,B,width,*self.around(taps[i],taps[j],width))
                first,last = (i,j) if s==1 else (j,i)
                a,b = led(first,4),led(last,2)
                # Reuse the same 45-degree step relative to the receive pad.
                t = offset(b,-s*3.25)
                z = offset(t,-s*1.5,-s*1.5)
                self.trace(self.chain[first],B,.18,*self.around(a,z,.18),t,b)
            left,right = line[0],line[-1]
            for k,x in [(left,-.95),(right,self.right_edge)]:
                if x>0 and r and self.split_edge:
                    # A split rank needs a second supply from the lower rail.
                    # Avoid the return of the adjacent vertical cell.
                    if order==0:
                        tap = self.via(POWER,taps[k],.6)
                        self.trace(POWER,F,.52,tap,(tap[0],self.H+1.35))
                    continue
                if self.framed and k==left:
                    q=self.via(POWER,(PITCH,taps[k][1]),.6)
                    self.trace(POWER,B,width,taps[k],q)

                    continue
                q = self.via(POWER,(4.4 if x<0 and order else x,taps[k][1]),.6)
                if q[0]!=x:
                    self.trace(POWER,F,.52,q,(x,q[1]))
                self.trace(POWER,B,width,*self.around(taps[k],q,width))
            ends.append((taps[left][1],taps[right][1]))
            entry,exit_key = (left,right) if s==1 else (right,left)
            if previous is not None and not (self.framed and s==1):
                a,b = led(previous,4),led(entry,2)
                x = self.border[2][0]-.44 if self.framed else (.4 if s==1 else self.W-.4)
                self.trace(self.chain[previous],B,.18,
                           *self.around(a,(x+s*1.3,a[1]),.18),
                           (x,a[1]-1.3),(x,b[1]+1.3),(x+s*1.3,b[1]),b)
            previous = exit_key
        y = self.bottom
        if self.framed:
            self.trace(POWER,F,.60,(PITCH,ends[-1][0]),(PITCH,ends[0][0]))
        for s,x in [(-1,self.left_edge),(1,self.right_edge)]:
            if self.framed:
                self.trace(POWER,F,.70,(x,ends[-1][1] if s>0 else 2.45),(x,y-.64),
                           (x-s*.64,y),(self.x+5.9,y))
            else:
                self.trace(POWER,F,.70,*[(x,v[int(s>0)]) for v in reversed(ends)],
                           (x,y-1.6),(x-s*1.6,y),(self.x+5.9,y))

    def cross_controller(self,i,j):
        """Leave two channels along the case edge for the split lower rank."""
        row = 'ROW'+str(len(self.rows)-1)
        for k,s in [(i,-1),(j,1)]:
            pad = self.pad('D'+str(k),1)
            t = self.via(row,(self.x+s*8.69,pad[1]))
            self.trace(row,B,.2,pad,t)
            self.trace(row,F,.2,t,self.at(s*8.69,10.15),self.at(s*7.69,11.15),self.at(0,11.15))
            a = self.pad('LED'+str(k),4 if s<0 else 2)
            n = self.chain[i]
            z = self.via(n,self.at(s*9.24,6.15 if s<0 else 6.62))
            q = z[0]+s*abs(a[1]-z[1]),a[1]
            self.trace(n,B,.18,z,*self.around(q,a,.18))
            self.trace(n,F,.18,z,self.at(s*9.24,10.15),self.at(s*7.79,11.6),self.at(0,11.6))
        t = self.pin[row]
        self.trace(row,B,.2,t,(t[0]-1.8,t[1]),(t[0]-3.515,self.y+3.965),
                   (self.x-8.69,self.y+3.965))

    def south_return(self,net,port,pin):
        # Spare south pins feed under the footprint. A common elbow keeps
        # these lanes in order up to the narrow east trunk.
        escapes = ((1.89,-.80),(2.32,-.14),(3.50,3.78))
        via = self.via(net,self.at(*escapes[pin]))
        pad = self.pin[net]
        self.trace(net,B,.17,pad,elbow(pad,via),via)
        u = self.x+3.55+pin*.44
        v = self.x+7.05+pin*.16
        self.trace(net,F,.17,via,(u,via[1]-u+via[0]),(u,port[1]+v-u),(v,port[1]),port)

    def fit_banks(self, stations):
        # Keep the bank straight from the last turn to the via ladder.
        # The two faces share one pitch and translation, including the vias.
        width = .18
        back_offset = self.back_offset
        for side in (-1,1):
            lanes = [b for b in self.spec['banks'] if b['side']==side and not b.get('aux')]
            pitch = self.spec.get('east_pitch', LANE) if side>0 else LANE
            self.bank_pitch[side] = pitch
            bounds = []
            for lane in lanes:
                x = lane['via_x']
                a,b = sorted((self.x, x))
                limit = min((v-radius-self.hole_gap-width/2-back_offset
                             for (u,v),radius in self.holes if a<=u<=b and v>lane['y']+back_offset),
                            default=math.inf)
                bounds.append(limit)
            # Leave valid layouts untouched. Reserve 25 microns of extra
            # clearance only when a lane actually needs to move.
            if not any(lane['y'] > v+1e-6 for lane,v in zip(lanes,bounds)):
                continue
            window = []
            for lane, limit in zip(lanes,bounds):
                x = lane['via_x']
                a,b = sorted((x, stations[lane['column']]))
                lo = max(led_floor(self.led_limits, a,b,width/2,front=True),
                         led_floor(self.led_limits, x,x,.25)-.16,
                         led_floor(self.led_limits, min(self.x,x),max(self.x,x),width/2)-back_offset)
                window.append((lo,limit-.025))
            origin, pitch = fit_parallel_lanes(lanes[0]['y'], pitch, width+self.copper_gap+.005, window)
            for i, lane in enumerate(lanes):
                lane['y'] = round(origin + i*pitch, 6)
            self.bank_pitch[side] = pitch

    def column_spine(self,c,pads):
        for a,b in zip(pads,pads[1:]):
            # Delay diagonal entry until the reverse LED aperture has cleared.
            if b[1]-a[1] < PITCH/2:
                self.trace('COL'+str(c),F,.2,a,elbow(a,b),b)
                continue
            required = abs(b[0]-a[0])
            start = a[1]+8.05
            if b[1]-a[1]-required < 8.05:
                q = a[0],start
                self.trace('COL'+str(c),F,.2,a,q,elbow(q,b,True),b)
            else:
                self.trace('COL'+str(c),F,.2,a,elbow(a,b),b)

    def columns(self):
        stations = {}
        taps_y = {lane["column"]: lane["y"] for lane in self.spec["banks"]} if self.inset else {}
        lift = {}
        slots = {i:[] for i in range(len(self.spec['banks'])+1)}
        for line in (self.rows if self.inset else self.rows[:-1]):
            for k in line:
                slots[self.keys[k]['matrix'][1]].append(self.pad('SW'+str(k),1))
        for c,pads in slots.items():
            a = pads[-1]
            if self.y-a[1] > PITCH*1.5:
                # A missing switch leaves a lane through the gap between sockets.
                cross = sorted(self.keys[k]['center_mm'][0] for k in self.rows[-2])
                gaps = [u+8.8 for u,v in zip(cross,cross[1:]) if u<a[0]+3 and v>a[0]-3]
                gaps.extend([min(cross)-8.8, max(cross)+8.8])
                x = min(gaps,key=lambda v:abs(v-a[0]))
                if min(abs(a[0]-u) for u in cross)>PITCH*.52:
                    x = a[0]
                if c == len(slots)-1 and slots[c-1][-1][0] >= x:
                    # An outer lane may skip several rows. Stay outboard of
                    # the last socket instead of folding through its neighbour.
                    x = self.W-1.45
                    pads.append((x,a[1]+PITCH))
                pads.append((x,self.y-PITCH))
            if self.spec.get('east_pitch',LANE) < LANE:
                # Prepare the join before the first chamfer of a detour.
                # Otherwise its vertical leg can slice through later lanes.
                x0,y0 = pads[-1]
                for (u,v),radius in self.holes:
                    if x0>self.x and self.y-11 < v < self.y-4 and u-6.8<x0<u:
                        x0 = u-6.8
                if x0 != pads[-1][0]:
                    if y0 == self.y-PITCH:
                        pads[-1]=(x0,y0)
                    else:
                        x1,y1=pads[-1]
                        shoulder = max(self.y-10.91-x1+x0, y1+6.6)
                        lift[c] = shoulder+x1-x0
                        pads.extend([(x1,shoulder),(x0,lift[c])])
            stations[c]=pads[-1][0]
            if c in taps_y:
                # A wide bottom key leaves one column short and displaces the
                # other. Land the via on its existing vertical or diagonal.
                y = taps_y[c]
                if pads[-1][1] < y:
                    pads.append((pads[-1][0], y))
                else:
                    a, b = pads[-2:]
                    turn = elbow(a, b)
                    delta = max(0, y - turn[1])
                    stations[c] = round(a[0] + math.copysign(delta, b[0] - a[0]), 6)
            self.column_spine(c,pads)
        if self.inset:
            from smilepcb.stm32.inset import taps
            return taps(self,stations)
        self.fit_banks(stations)
        spans = []
        for lane in self.spec['banks']:
            a,b = sorted((stations[lane['column']],lane['via_x']))
            spans.append((a,b,lane['y']))
        first_south = min((b['index'] for b in self.spec['banks'] if b.get('aux')
                           and self.pin['COL'+str(b['column'])][1]>self.y),default=0)
        for bank in self.spec['banks']:
            c,s,i = bank['column'],bank['side'],bank['index']
            n = 'COL'+str(c)
            t = self.pin[n]
            a = slots[c][-1]
            y = bank['y']
            z = (a[0]-s*.62,y)
            if bank.get('aux'):
                self.trace(n,F,.18,a,(a[0],y-.62),*self.around(z,(bank['via_x'],y),.18,spans))
                if t[1]>self.y:
                    self.south_return(n,(bank['via_x'],y),i-first_south)
                else:
                    self.irregular.add(n)
                continue
            q = self.via(n,(bank['via_x'],y+.16))
            self.trace(n,F,.18,a,(a[0],y-.62),*self.around(z,offset(q,s*.16,-.16),.18,spans),q)
            height = y+self.back_offset
            pitch = self.bank_pitch[s]
            turn = self.x+s*(9.23+i*(LANE*(math.sqrt(2)-1) if pitch==LANE else .42*math.sqrt(2)-pitch))
            vert = self.x+s*bank_offset(i)
            first = self.pin['COL'+str(self.spec['middle']+s)]
            foot = self.x+s*(5.78+.42*math.sqrt(2)*i-(t[1]-first[1]))
            self.trace(n,B,.18,q,elbow(q,(turn,height),True),(turn,height),
                       (vert,height+abs(turn-vert)),(vert,t[1]-abs(foot-vert)),(foot,t[1]),t)
        c = self.spec['middle']
        n = 'COL'+str(c)
        a = slots[c][-1]
        t = self.via(n,self.at(2.05,-6.3675))
        self.trace(n,F,.2,a,elbow(a,t),t)
        self.trace(n,B,.18,t,elbow(t,self.pin[n],True),self.pin[n])
        for k in self.rows[-1]:
            c = self.keys[k]['matrix'][1]
            x = stations[c]
            n = 'COL'+str(c)
            a = self.pad('SW'+str(k),1)
            handoff = lift.get(c,self.y-10.91)
            if a[0]-x > a[1]-handoff and self.spec.get('east_pitch',LANE)<LANE:
                handoff = max(handoff,self.y-10.10)
            # A wide displacement starts with a horizontal B.Cu leg.
            # If it crosses the LED, slide the via down its own F.Cu stem.
            bend = elbow((x,handoff),a)
            if abs(bend[0]-x) > 1e-6:
                left,right = sorted((x,bend[0]))
                handoff = max(handoff,led_floor(self.led_limits, left,right,.1))
            t = self.via(n,(x,handoff))
            if abs(x-self.x) < 15.15+self.spec['pitch']*len(self.spec['banks']):
                side = 1 if x>self.x else -1
                end = max(abs(q['via_x']-self.x) for q in self.spec['banks'] if q['side']==side)
                xx = self.x+side*(end+1.6)
                p1 = offset(t,side*.76,.76)
                p2 = (xx-side*1.1,p1[1])
                p3 = (xx,p2[1]+1.1)
                if side*(p2[0]-p1[0])>0:
                    self.trace(n,B,.2,t,p1,p2,p3,elbow(p3,a),a)
                    continue
            self.trace(n,B,.2,t,elbow(t,a),a)

    def north(self):
        taps = [self.keys[k]['center_mm'] for k in self.spec['taps']]
        for r,(x,y) in enumerate(taps):
            n = 'ROW'+str(r)
            dx = PITCH/2+.125-.79*r
            prev = self.via(n,(x+dx,y+2.39))
            for u,v in taps[r+1:]:
                bend = x+dx,y+6.25+r*.325-max(0,len(taps)-4)*.85
                z = u+dx,bend[1]+abs(u-x)
                self.trace(n,F,.18,prev,bend,z)
                prev = z
                x,y = u,v
            end = self.via(n,(self.x-.65-r*min(.82,3.0/(len(taps)-1)),self.y-6.45))
            bend = x+dx,y+3.555-max(0,self.x-x-17.55)
            self.trace(n,F,.18,prev,bend,elbow(bend,end,True),end)
            dest = self.pin[n]
            self.trace(n,B,.18,end,elbow(end,dest,True),dest)

    def usb(self):
        for n,i in [('USB_DM',2),('USB_DP',3)]:
            a = self.pin[n]
            b = self.pad('J_UDB',i)
            self.trace(n,B,.18,a,(a[0],b[1]-1.45),(b[0],b[1]-1.2),b)

    def draw(self):
        self.ranks()
        self.columns()
        if self.inset:
            from smilepcb.stm32.inset import links
            return links(self)
        self.north()
        self.usb()

    def supplies(self):
        if self.inset:
            from smilepcb.stm32.inset import power
            return power(self)
        v = '+3V3'
        u = lambda i:self.pad('U_MCU',i)
        a = self.at
        self.trace(v,B,.28,u(1),a(-2.75,-3.35),a(-3.35,-2.75),u(48))
        for pin,x,y in [(1,-2.75,-2.6),(9,1.25,-2.8),(24,2.78,2.75),(36,-2.75,2.73)]:
            src = a(-2.75,-3.35) if pin==1 else u(pin)
            self.trace(v,B,.25,src,self.via(v,a(x,y)))
        self.trace(v,F,.35,a(-2.75,-2.6),a(-1.5,-1.35),a(-1.5,1.48),a(-2.75,2.73))
        self.trace(v,F,.35,a(-1.5,-.25),a(1.25,-.25),a(2.78,1.28),a(2.78,2.75))
        self.trace(v,F,.35,a(1.25,-2.8),a(1.25,-.25))
        for pin,ref in [(1,'C_VDD1'),(9,'C_VDDA'),(24,'C_VDD2'),(36,'C_IO2'),(7,'C_NRST')]:
            n = 'NRST' if pin==7 else v
            t = self.pad(ref,1)
            self.trace(n,B,.24,u(pin),elbow(u(pin),t),t)
        self.trace('BOOT0',B,.18,u(44),self.via('BOOT0',a(-2.93,-.75)))
        if not self.spec.get('bottom_smt'):
            self.trace('BOOT0',F,.18,a(-2.93,-.75),self.pad('R_BOOT',1))
        self.trace('SWCLK',B,.18,u(37),a(-5.45,2.75),self.via('SWCLK',a(-5.50,2.8)))
        self.trace('SWDIO',B,.18,u(34),a(-1.75,2.35),self.via('SWDIO',a(-2.65,1.45)))
        for pin,x,y in [(47,-5.43,-2.25),(35,-2.25,5.44),(8,.20,-2.53)]:
            z = self.via('GND',a(x,y))
            self.trace('GND',B,.18,u(pin),elbow(u(pin),z),z)
        exits = {}
        for pin,x,y in [(31,-.65,2.65),(30,.1,2.65),(29,.85,2.65)]:
            n = next(n for n,pt in self.pin.items() if pt==u(pin))
            z = self.via(n,a(x,y))
            exits[n] = z
            self.trace(n,B,.18,u(pin),elbow(u(pin),z),z)
        if self.spec.get('bottom_smt'):
            return self.bottom_supplies(exits)
        # Cross the two low-current edge channels on the connector face.
        tap = self.via(POWER,a(6.7,10.05),.60)
        contact = self.via(POWER,(self.x+5.9,self.H+1.35),.60)
        self.trace(POWER,B,.55,tap,elbow(tap,contact),contact)
        # Route switched power round the outside of the switch. Keep a
        # slot beside it for the shared return on the regulator side.
        boot = self.pad('U_RGB_POWER',6)
        bulk = self.pad('C_RGB_BULK',1)
        self.trace(POWER,F,.36,boot,elbow(boot,bulk),bulk,a(7.63,5.78),
                   a(8.19,6.34),a(8.19,9.3),a(7.44,10.05),tap)
        self.trace(POWER,F,.4,tap,elbow(tap,self.pad('R_RGB_QOD',2)),self.pad('R_RGB_QOD',2))
        ref = self.via('GND',a(4.62,7.10))
        self.trace('GND',F,.23,self.pad('U_RGB_POWER',2),ref)
        self.trace('GND',B,.23,self.pad('C_OUT',2),a(3.92,6.4),ref)
        self.trace('GND',B,.23,ref,a(4.62,7.85),self.pad('C_BULK',2))
        # The +5V pass joins C_RGB_CT.2 to VIN. Never stitch it to GND.
        # Start the serial chain on the exposed side of the bottom rank.
        start = self.pad('R_RGB_OUTPUT',1)
        led = self.pad('LED'+str(self.rows[-1][0]),2)
        finish = self.via('RGB_0',offset(led,-4.75))
        shelf = self.y+4.54
        jump = self.via('RGB_0',self.at(-7.3,5.25))
        land = self.via('RGB_0',self.at(-10.65,5.25))
        self.trace('RGB_0',F,.18,start,elbow(start,jump),jump)
        self.trace('RGB_0',B,.18,jump,land)
        self.trace('RGB_0',F,.18,land,(land[0]-.71,shelf),
                   (finish[0]+finish[1]-shelf,shelf),finish)
        self.trace('RGB_0',B,.18,finish,led)

    def bottom_supplies(self, exits):
        # Bond the reset capacitor to the neighbouring return. A strip of
        # pour inside this pair alone would become an isolated island.
        self.trace('GND', B, .20, self.pad('C_NRST', 2), self.pad('C_VDDA', 2))
        cap = self.pad('C_RGB_BULK', 1)
        sw = self.pad('U_RGB_POWER', 6)
        tap = self.via(POWER, offset(cap, 0, 1.25), .60)
        self.trace(POWER, B, .40, sw, elbow(sw, cap), cap, tap)
        self.trace(POWER, F, .55, tap, (tap[0], self.bottom))

        # Follow the ordered GPIO exits. 0.46 mm along the horizontals,
        # (0.46 + 0.19) / sqrt(2) mm normal to the common diagonal.
        lanes = [('RGB_ENABLE', 'R_RGB_ENABLE', -1),
                 ('RGB_OUTPUT_ENABLE', 'R_RGB_OE', -1),
                 ('RGB_DATA', 'R_RGB_INPUT', 1)]
        for i, (net, resistor, direction) in enumerate(lanes):
            src = exits[net]
            end = self.pad(resistor, 1)
            dst = self.via(net, offset(end, 0, direction))
            self.trace(net, B, .18, dst, end)
            x, y = self.at(4 + i * .19, 3.41 + i * .46)
            h = self.y - 3.60 + i * .46
            turn = (x + y - h, h)
            self.trace(net, F, .18, src, elbow(src, (x, y), True), (x, y),
                       turn, elbow(turn, dst), dst)

        # Cross the last-row return on the back. On the front the lane
        # runs between the data feeder and the MCU ground via.
        start = self.pad('R_RGB_OUTPUT', 1)
        led = self.pad('LED' + str(self.rows[-1][0]), 2)
        finish = self.via('RGB_0', offset(led, -4.75))
        land = self.via('RGB_0', self.at(-10.65, 4.67))
        jump = self.via('RGB_0', self.at(-7.3, 4.67))
        source = self.via('RGB_0', offset(start, 0, 1.03))
        self.trace('RGB_0', B, .18, start, source)
        turn = (self.x + 8.2, source[1])
        self.trace('RGB_0', F, .18, source, turn, elbow(turn, jump, True), jump)
        self.trace('RGB_0', B, .18, jump, land)
        self.trace('RGB_0', F, .18, land, elbow(land, finish), finish)
        self.trace('RGB_0', B, .18, finish, led)

    def supports(self,deadline):
        if self.inset:
            from smilepcb.stm32.inset import finish
            return finish(self,deadline)
        from smilepcb.keyboard_routing.local_router import LocalRouter
        from smilepcb.keyboard_routing.native_graph import route_components
        self.pcb.BuildConnectivity()
        for width,nets in [(.4,['+5V_RGB','+5V']),(.24,['+3V3']),
                           (.17,['RGB_BUFFER','RGB_CT','RGB_QOD','RGB_0','RGB_DATA',
                                 'RGB_OUTPUT_ENABLE','RGB_ENABLE','BOOT0','SWDIO','SWCLK','NRST'])]:
            router = LocalRouter(self.pcb,deadline=deadline,compact=True,
                                 track_width_nm=round(width*1e6),path_policy=Geometry())
            router.grid_step = 200000
            # Use the same budget for support and overflow nets. Subsecond
            # cutoffs can strand a short link when other KiCad jobs run.
            router.connection_budget_s = 3.5
            router.search_budget_s = 3
            router.via_cost_nm = 1900000
            route_components(self.pcb,router,set(nets),refresh_components=True)
            if self.spec.get('bottom_smt'):
                from smilepcb.stm32.single_side import retry_interrupted
                recovered = retry_interrupted(self.pcb, router, route_components)
                if recovered:
                    print('Recovered interrupted support connections', recovered, file=sys.stderr)
            print('routed',nets[0],len(router.added),file=sys.stderr,flush=True)
        if self.irregular:
            route_components(self.pcb,router,self.irregular,refresh_components=True)

    def pour(self):
        for layer in (F,B):
            zone = p.ZONE(self.pcb)
            zone.SetLayer(layer)
            zone.SetNet(self.pcb.FindNet('GND'))
            zone.SetLocalClearance(210000)
            zone.SetMinThickness(200000)
            zone.SetPadConnection(p.ZONE_CONNECTION_FULL)
            zone.Outline().NewOutline()
            for pt in self.border:
                zone.Outline().Append(point(pt))
            self.pcb.Add(zone)

    def stitch(self):
        from smilepcb.keyboard_routing.local_router import LocalRouter
        from smilepcb.keyboard_routing.native_graph import stitch_zones
        self.pcb.BuildConnectivity()
        filler = p.ZONE_FILLER(self.pcb)
        for step in range(3):
            filler.Fill(self.pcb.Zones())
            self.pcb.BuildConnectivity()
            print('poured',step,file=sys.stderr,flush=True)
            if step==2:break
            router = LocalRouter(self.pcb,deadline=time.monotonic()+15,compact=True,
                                 track_width_nm=180000,path_policy=InsetReturns() if self.inset or self.spec.get("direct_scan") else None)
            router.grid_step = 200000
            count = stitch_zones(self.pcb,router,{'GND'})
            print('bridges',count,file=sys.stderr,flush=True)
            if not len(router.added):break


def run(request):
    from smilepcb.keyboard_native import pad_gaps, validate
    project = Path(request['project'])
    board = project/'keyboard.kicad_pcb'
    start = time.monotonic()
    spines = Spines(project,request)
    if spines.inset:
        spines.channel_solver = request['channel_solver']
    spines.draw()
    spines.supplies()
    spines.supports(min(start+request['budget_s'], time.monotonic()+90))
    spines.pour()
    spines.stitch()
    if not p.SaveBoard(str(board),spines.pcb):
        raise OSError('Failed to write the routed PCB')
    saved = p.LoadBoard(str(board))
    validate(saved,dict(board=str(board)))
    if spines.spec.get('bottom_smt'):
        front = sorted(f.GetReference() for f in saved.GetFootprints()
                       if f.GetLayer() != B and not f.GetReference().startswith(('TP', 'STAB')))
        if front:
            raise SpineUnavailable(f'Unexpected components on the front: {front}')
    usb = verify_usb_pair(saved,max_length_nm=request['usb_max_length_nm'])
    return dict(copper_layers=saved.GetCopperLayerCount(),pad_gaps=pad_gaps(saved),
                via_count=sum(isinstance(t,p.PCB_VIA) for t in saved.GetTracks()),
                usb_mm=usb,planned_lanes=len(spines.spec['banks']),
                bank_pitch_mm=spines.bank_pitch, routed_banks=spines.spec['banks'],
                controller_mm=spines.spec['center'])


if __name__ == '__main__':
    try:
        result = run(json.load(sys.stdin))
    except SpineUnavailable as error:
        # Keep unsupported geometry distinct from native crashes or invalid output.
        result = {'unavailable': str(error)}
    print(json.dumps(result))
