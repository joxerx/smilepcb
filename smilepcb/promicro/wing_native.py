"""Tilted switch banks with common decoder lanes below the thumb clusters."""
from collections import defaultdict
import math
from ..key_pose import local, turn
from ..keyboard_routing.cleanup import remove_tails
from ..stm32 import channel_solver
from ..stm32.spine_native import F,B,POWER
from ..keyboard_routing.spine_plan import PITCH
from .profile import NOTCH
from .spine_native import ModuleSpines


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
                if a['angle_deg']!=b['angle_deg'] or max(a['size_u']+b['size_u'])>=2:
                    continue
                dx,dy=self.relative(a,b['center_mm'])
                if abs(dy)>.38*PITCH or dx<.96*PITCH or dx>2.75*PITCH:
                    continue
                def link(net,width,start,end,y,extra=()):
                    axis=dx/2-math.copysign(math.sqrt(2)-1,dy)*(y-4.8)
                    path=self.transition(start,end,axis)
                    if extra:
                        path=path+extra if s>0 else extra+path
                    self.trace(net,B,width,*(local(a,*pt) for pt in path))
                if a['matrix'][0]==b['matrix'][0]:
                    link('ROW'+str(a['matrix'][0]),.20,(3.16,2.39),(dx+3.16,dy+2.39),2.39)
                if self.spec.get('direct_scan'):
                    continue
                h=7.65 if s>0 else 3.07
                for key in (a,b):
                    t=key['id']
                    if t not in tapped:
                        self.trace(POWER,B,.32,self.pad('LED'+str(t),3),local(key,s*2.725,h))
                        tapped.add(t)
                link(POWER,.44 if s>0 else .36,(s*2.725,h),(dx+s*2.725,dy+h),h)
                if s>0:
                    link(self.chain[i],.18,(2.725,4.43),(dx-7.475,dy+4.43),4.43,
                         ((dx-5.975,dy+5.93),(dx-2.725,dy+5.93)))
                else:
                    link(self.chain[j],.18,(7.475,5.93),(dx-2.725,dy+5.93),5.93,
                         ((2.725,4.43),(5.975,4.43)))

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
            end=line[-1]
            if max(end['size_u'])>=2:
                continue
            y=self.H+1.25-pitch*(count-1-c)
            x=self.x+8-pitch*c
            p=local(end,-3.81,7.7)
            d=min(3.,y-p[1]-.3)
            if d<=0 or abs(p[0]-x)<d:
                continue
            self.trace(net,F,.18,self.pad('SW'+str(end['id']),1),p,(p[0],y-d),
                       (p[0]+(-d if right else d),y),(x,y))
        for c in sorted(set(i for i,_ in banks)):
            x=self.x+8-pitch*c
            y=self.H+1.25-pitch*(count-1-c)
            net='COL'+str(c)
            if c:
                bridge=self.H+1.25-pitch*(count-1)-.85-.6*c
                self.trace(net,B,.18,self.via(net,(x,y)),self.via(net,(x,bridge)))
                y=bridge
            self.trace(net,F,.18,(x,y),(x,self.y+46))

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
