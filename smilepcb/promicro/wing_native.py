"""Tilted switch banks with common decoder lanes below the thumb clusters."""
from collections import defaultdict
import math
from ..key_pose import local, turn
from ..keyboard_routing.cleanup import remove_tails
from ..stm32 import channel_solver
from ..stm32.spine_native import F,B,POWER,point
from ..keyboard_native import p as pcbnew
from ..keyboard_routing.local_router import LocalRouter
from ..keyboard_routing.spine_plan import PITCH
from .profile import NOTCH
from .wing_plan import clear_rank_gap, data_path, fan_paths
from .spine_native import ModuleSpines
from .column_contour import contour


class WingSpines(ModuleSpines):
    def local_angle(self,u,v):
        for angle in self.angles:
            x,y=map(abs,turn(u.x-v.x,u.y-v.y,-angle))
            if min(x,y,abs(x-y))<5:
                return True
        return False

    def relative(self,key,pt):
        return turn(*(a-b for a,b in zip(pt,key['center_mm'])),-key['angle_deg'])

    def cell(self,i,s):
        k=self.keys[i]
        def q(x,y):
            return local(k,x,y)
        self.trace('KEY'+str(i),B,.20,self.pad('SW'+str(i),2),q(3.16,-4.46),self.pad('D'+str(i),1))
        if self.spec.get('direct_scan'):
            return
        led,cap='LED'+str(i),'C_LED'+str(i)
        self.trace(POWER,B,.32,self.pad(led,3),self.pad(cap,1))
        for ref,j,dx in [(cap,2,.96),(led,1,-2.065)]:
            pt=self.pad(ref,j)
            u,v=self.relative(k,pt)
            self.trace('GND',B,.24,pt,self.via('GND',q(u+s*dx,v)))

    def ranks(self):
        tapped=set()
        for line,s in zip(self.rows,self.spec['signs']):
            for i in line:
                self.cell(i,s)
            for i,j in zip(line,line[1:]):
                a,b=self.keys[i],self.keys[j]
                if max(a['size_u']+b['size_u']) >= 2:
                    continue
                h=7.65 if s>0 else 3.07
                if a['angle_deg'] != b['angle_deg']:
                    fan = fan_paths(a,b,s)
                    if fan is None:
                        continue
                    row, supply, data = fan
                else:
                    dx,dy=self.relative(a,b['center_mm'])
                    if not .96*PITCH <= dx <= 2.75*PITCH:
                        continue
                    if abs(dy) > .38*PITCH and not clear_rank_gap(a,b,dx,dy,self.keys.values()):
                        continue
                    def lane(x,y):
                        axis=dx/2-math.copysign(math.sqrt(2)-1,dy)*(y-4.8)
                        # Leave the row diagonal clear of the next socket
                        # on large downward steps. Shift the power bend too.
                        if dy > 0:
                            axis -= max(0., (dy - (dx - 2 * PITCH / 3)) / 2)
                        path=self.transition((x,y),(dx+x,dy+y),axis)
                        return tuple(local(a,*pt) for pt in path)
                    row=lane(3.16,2.39)
                    supply=lane(s*2.725,h)
                    data=tuple(local(a,*pt) for pt in data_path(dx,dy,s))
                if a['matrix'][0]==b['matrix'][0]:
                    self.trace('ROW'+str(a['matrix'][0]),B,.20,*row)
                if self.spec.get('direct_scan'):
                    continue
                for key,endpoint in ((a,supply[0]),(b,supply[-1])):
                    t=key['id']
                    if t not in tapped:
                        self.trace(POWER,B,.32,self.pad('LED'+str(t),3),endpoint)
                        tapped.add(t)
                self.trace(POWER,B,.44 if s>0 else .36,*supply)
                self.trace(self.chain[i if s > 0 else j], B, .18, *data)

    def columns(self):
        banks=defaultdict(list)
        for k in self.keys.values():
            banks[k['matrix'][1],k['center_mm'][0]>self.x].append(k)
        pitch=.57
        count=max(c for c,side in banks)+1
        self.bank_pitch['collector']=pitch
        for (c,right),line in sorted(banks.items()):
            net='COL'+str(c)
            line.sort(key=lambda k:k['center_mm'][1])
            for a,b in zip(line,line[1:]):
                if a['angle_deg']!=b['angle_deg'] or max(a['size_u']+b['size_u'])>=2:
                    continue
                dx,dy=self.relative(a,b['center_mm'])
                if abs(dx)>.6*PITCH or not .95*PITCH<dy<1.1*PITCH:
                    continue
                path=self.transition((-2.54,-3.81),(dy-2.54,dx-3.81),8.55)
                self.trace(net,F,.18,*(local(a,x,y) for y,x in path))
        ports = {}
        for c in sorted(set(i for i,_ in banks)):
            x=self.x+8-pitch*c
            y=self.H+1.25-pitch*(count-1-c)
            ports[c] = x,y
            net='COL'+str(c)
            if c:
                bridge=self.H+1.25-pitch*(count-1)-.85-.6*c
                self.trace(net,B,.18,self.via(net,(x,y)),self.via(net,(x,bridge)))
                y=bridge
            self.trace(net,F,.18,(x,y),(x,self.y+46))

        ends = {(c, right): line[-1] for (c, right), line in banks.items()}
        if self.contoured_columns(ends, ports, pitch):
            return
        # A deep thumb can intersect an adjacent horizontal collector.
        # Reserve only legal drops. The channel solver reconnects the others.
        index = LocalRouter(self.pcb, compact=True)
        lanes = []
        for (c,right),end in ends.items():
            if max(end['size_u'])>=2:
                continue
            x,y=ports[c]
            p=local(end,-3.81,7.7)
            d=min(3.,y-p[1]-.3)
            if d<=0 or abs(p[0]-x)<d:
                continue
            path = [self.pad('SW'+str(end['id']),1),p,(p[0],y-d),
                    (p[0]+(-d if right else d),y),(x,y)]
            candidate = ('COL'+str(c), path)
            if self.contour_clear(index, [*lanes, candidate]):
                lanes.append(candidate)
        for net, path in lanes:
            self.trace(net, F, .18, *path)

    def contoured_columns(self, ends, ports, pitch):
        # Try one shared clearance from the bottom switches. A different
        # offset for each lane would destroy the pitch at the bends.
        index = None
        banks = [{c:k for (c,r),k in ends.items() if r == right}
                 for right in (False, True)]
        # The switch pad sits off center. Slide the common knees toward
        # the key gap if the nominal diagonal hits a return via or hole.
        for margin in (8.1, 7.8, 8.5, 8.9, 9.2):
            proposals = []
            for keys, sign in zip(banks, (1, -1)):
                for shift in (0., 1., 1.5, 2., 2.5, 3.):
                    paths = contour(keys, ports, sign, pitch, margin, shift=sign*shift)
                    if not paths:
                        continue
                    lanes = []
                    for c, path in paths.items():
                        pad = self.pad('SW'+str(keys[c]['id']), 1)
                        lanes.append(('COL'+str(c), [pad, *path]))
                    if index is None:
                        index = LocalRouter(self.pcb, compact=True)
                    if self.contour_clear(index, proposals + lanes):
                        proposals.extend(lanes)
                        break
                else:
                    break
            if len(proposals) != len(ends):
                continue
            for net, path in proposals:
                self.trace(net, F, .18, *path)
            self.collector_margin = margin
            return True
        return False

    def contour_clear(self, index, proposals):
        # Check static copper, holes and milled windows as well as crossings
        # of the new lanes with each other, before changing either bank.
        added = []
        clearance = pcbnew.FromMM(self.copper_gap)
        for net, path in proposals:
            for a,b in zip(path,path[1:]):
                piece = pcbnew.SHAPE_SEGMENT(point(a),point(b),pcbnew.FromMM(.18))
                if not index.clear(piece,F,net):
                    return False
                if any(name != net and pcbnew.SHAPE.Collide(piece, other, clearance)
                       for name, other in added):
                    return False
                added.append((net,piece))
        return True

    def draw(self):
        self.angles={k['angle_deg'] for k in self.keys.values()}
        self.ranks()
        self.columns()
        if not self.spec.get('direct_scan'):
            self.power_return()

    def supports(self,deadline):
        a,b=NOTCH
        box=(-1.4,-1.4,round(self.W+1.4,6),round(self.H+2,6))
        channel_solver.wire(self,self.channel_solver,deadline,0,0,box,
                            keepouts=[(self.x-a,self.y,self.x+a,self.y+b)])
        # A channel may join an exposed collector on its interior. Trim to
        # the first contact, including unused layer bridges on the collector.
        protected={t.m_Uuid.AsString() for t in self.pcb.GetTracks()
                   if not t.GetNetname().startswith('COL')}
        remove_tails(self.pcb,protected=protected)
