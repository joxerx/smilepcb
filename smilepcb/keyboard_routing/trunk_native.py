"""Materialize a pair of reserved lanes on a verified column turn."""
from math import dist, sqrt
from time import monotonic

from smilepcb.native_worker import p
from .cross_bank_native import _lead, _bridge, FACES
from .cross_bank import banks
from .grid_search import valid_plan, plan_path
from .local_router import LocalRouter, vec, xy
from .polish_geometry import octile, valid_shape, shape_score


def _leads(board, items, roles, allowed, b, pairs):
    leads=[]
    for name,pin in pairs:
        editable={u for u in allowed if roles.get(u)=='row_access' and items[u].GetNetname()==name}
        retained=[t for u,t in items.items() if u not in editable and t.GetNetname()==name]
        path,ids=_lead(items,editable,retained,pin,b.layer)
        if not ids or any(items[u].GetClass()=='PCB_TRACK' and items[u].GetWidth()!=b.width for u in ids):
            return
        taps=[]
        for t in retained:
            if (t.GetClass()!='PCB_TRACK' or roles.get(t.m_Uuid.AsString())!='row_trunk'
                or path[-1][0]!=t.GetLayer() or not t.HitTest(vec(path[-1][1]))):
                continue
            lo,hi=sorted(b.frame.local(q) for q in (xy(t.GetStart()),xy(t.GetEnd())))
            if lo[1]==hi[1] and hi[0]-lo[0]>8*b.pitch:
                taps.append((lo,hi,t.GetLayer()))
        leads.append((path,ids,taps))
    return leads


def _starts(b,lead,i,outside):
    path=lead[0]
    pch=b.pitch
    if not outside:
        x,y=b.frame.local(path[0][1])
        # Intersection of parallel 45 degree mitres and the common shoulder.
        cut=pch+round(i*pch*(2-sqrt(2)))
        for j in range(2,9):
            v=y+pch+i*pch+j*pch//4
            yield 0,v,[(x,y),(x,v-cut),(x+cut,v)]
    else:
        for j in range(1,10):
            v=b.outer[1]-j*pch//2
            for index in range(1,len(path)-1):
                f,q=path[index]
                if f==b.layer:
                    continue
                x,y=b.frame.local(q)
                if v<=y or x<0 or x>=b.outer[0]+y:
                    continue
                a=b.frame.local(path[index-1][1])
                z=(x+v-y,v)
                if a!=(x,y) and not valid_shape([a,(x,y),z]):
                    continue
                yield index,v,[(x,y),z]


def _heads(b,leads,names,outside,router,items,columns,plan):
    world=b.frame.world
    other=next(f for f in FACES if f!=b.layer)
    pitch=b.pitch
    sides=[]
    for i,(net,lead) in enumerate(zip(names,leads)):
        q=(b.outer[0] if outside else b.inner[0])+plan['offsets_nm'][i]
        options=[]
        for start,v,approach in _starts(b,lead,i,outside):
            if router.expired():
                return
            turn=q+v,v
            if turn[0]-approach[-1][0]<max(pitch,plan['shoulder_nm']//2):
                continue
            base=list(map(world,approach+[turn]))
            if outside:
                # The transition can be staggered along the diagonal if the
                # shoulder itself is occupied by a return or another via.
                for shift in range(0, 4*pitch, pitch//2):
                    via=world((q+v+shift,v+shift))
                    od=base+[via] if shift else base
                    if v+shift>=b.outer[1]-pitch+i*pitch and valid_plan(router,[(other,od)],[via],net):
                        base=od
                        break
                else:
                    continue
            high=(b.outer[2]-pitch-i*pitch if outside else b.inner[2]+pitch)
            for loc in range(high,v+5*pitch,-pitch//2):
                last=world((q+loc,loc))
                if not router.via_clear(last,net) or b.frame.local(last)[1]-b.frame.local(base[-1])[1]<4*pitch:
                    continue
                head=(base[-1:] if outside else base)+[last]
                blocks={u for a,z in zip(head,head[1:]) for u in
                         router.collisions(p.SHAPE_SEGMENT(vec(a),vec(z),b.width),b.layer,net)}
                if not blocks<=columns:
                    continue
                legs=([(other,base)] if outside else [])+[(b.layer,head)]
                vias=([base[-1]] if outside else [])+[last]
                options.append((start,v,loc,legs,vias,blocks))
                if len(options)>=3 and options[-3][:2]==(start,v):
                    break
        sides.append(options)
    both=[]
    for a in sides[0]:
        if router.expired():
            return
        for c in sides[1]:
            if not outside and c[1]-a[1]!=pitch:
                continue
            if outside and a[1]-c[1]!=pitch:
                continue
            if any(not router.via_pair_clear(q,t) for q in a[4] for t in c[4]):
                continue
            blocked=a[5]|c[5]
            slide=_bridge(router,items,blocked,columns,b,c[3][-1][1],names[1])
            if slide is None:
                continue
            score=(a[2]-a[1]+c[2]-c[1]) - abs(c[2]-a[2])*0.2
            both.append((-score,a,c,slide))
    yield from sorted(both,key=lambda z:(z[0],-z[1][0],-z[2][0]))


def _joins(b,lead,start,point):
    path,ids,taps=lead
    x,y=b.frame.local(point)
    for lo,hi,layer in taps:
        if lo[1]<=y:
            continue
        for offset in [0]+[j*k for j in range(1,13) for k in (-1,1)]:
            q=x+offset*b.pitch
            if lo[0]+b.pitch<q<hi[0]-b.pitch:
                yield len(ids),b.frame.world((q,lo[1])),layer,True
    for j in range(start+1,len(path)):
        f,t=path[j]
        if b.frame.local(t)[1]<y+2*b.pitch:
            continue
        if j==len(ids) or (path[j+1][0]==f and path[j-1][0]==f) or f!=b.layer:
            yield j,t,f,False


def _tail(b,lead,head,name,router):
    path=lead[0]
    start,vias=head[0],head[4]
    pt=vias[-1]
    other=next(f for f in FACES if f!=b.layer)
    options=[]
    for j,t,layer,tap in _joins(b,lead,start,pt):
        extra=[t] if layer!=other else []
        price=shape_score([q for f,q in path[start:j+1]],0)
        for seg in octile(pt,t):
            if not valid_shape(seg) or not valid_plan(router,[(other,seg)],extra,name):
                continue
            score=shape_score(seg,b.pitch)-price
            options.append((score,j,[(other,seg)],extra))
    if options:
        return min(options,key=lambda a:a[0])[1:]
    router.grid_step=b.pitch
    router.search_budget_s=1.6
    router.search_expansion_limit=6000
    router.via_cost_nm=4*b.pitch
    raw=list(_joins(b,lead,start,pt))
    if raw:
        j,t,layer,tap=min(raw,key=lambda e:dist(e[1],pt)-shape_score([q for f,q in path[start:e[0]+1]],0)*.75)
        if tap:
            from .grid_search import _search
            goals=[(p,f) for end,p,f,yes in raw if yes and end==j][:48]
            if _search(router,[(pt,other)],goals,name,preview=True):
                return j,router.last_plan['legs'],router.last_plan['vias']
        plan=plan_path(router,pt,t,other,layer,name)
        if plan:
            return j,plan[0],plan[1]
    return None


def _install(r,legs,vs,n,role,roles):
    if not valid_plan(r,legs,vs,n):
        return False
    mark=len(r.added)
    for f,points in legs:
        r.add_path(points,f,n)
    for v in vs:
        r.add_via(v,n)
    roles.update({u:role for u in r.added[mark:]})
    return True


def _pair(board,items,roles,allowed,deferred,deadline,b,pairs,plan):
    names=[q[0] for q in pairs]
    leads=_leads(board,items,roles,allowed,b,pairs)
    if not leads:
        return
    outside=plan['outside']
    cols={u for u in allowed if roles.get(u)=='column_access'}
    def index(skip):
        return LocalRouter(board,compact=True,track_width_nm=b.width,ignored_copper=skip,
                           deadline=deadline,deferred_zone_ids=deferred)
    skipped=set().union(*(set(l[1]) for l in leads))
    initial=index(skipped)
    for attempt,(_,a,c,slide) in enumerate(_heads(b,leads,names,outside,initial,items,cols,plan)):
        if monotonic()>=deadline or attempt>=4:
            break
        heads=[a,c]
        if attempt==0 and plan.get('field_windows'):
            from .field_gate_native import fit
            gate=fit(board,items,roles,allowed,deferred,min(deadline-2,monotonic()+5),
                     b,names,leads,plan,cols,initial,heads,slide)
            if gate:
                return gate
        remove=set(slide[1] if slide else ())
        trial=index(skipped|remove)
        added={}
        accepted=False
        try:
            if slide and not _install(trial,slide[2],[slide[3]],slide[0],'column_access',added):
                continue
            if not all(_install(trial,h[3],h[4],n,'row_access',added) for n,h in zip(names,heads)):
                continue
            tails=[]
            for n,h,lead in zip(names,heads,leads):
                sol=_tail(b,lead,h,n,trial)
                if not sol:
                    break
                j,legs,vs=sol
                if not _install(trial,legs,vs,n,'row_access',added):
                    break
                remove.update(lead[1][h[0]:j])
                tails.append((legs,vs))
            if len(tails)!=len(names) or monotonic()>=deadline:
                continue
            # Recheck against the retained pieces of both original leads.
            # During search, each staged path was indexed before its neighbour.
            check=index(remove|set(trial.added))
            if not all(valid_plan(check,h[3]+t[0],h[4]+t[1],n) for n,h,t in zip(names,heads,tails)):
                continue
            if slide and not valid_plan(check,slide[2],[slide[3]],slide[0]):
                continue
            for u in remove:
                board.Delete(items[u])
            accepted=True
            return dict(nets=list(b.nets),pitch_nm=b.pitch,joined_rows=names,
                        paths=[h[3]+t[0] for h,t in zip(heads,tails)],
                        vias=[h[4]+t[1] for h,t in zip(heads,tails)],
                        slid=slide[0] if slide else None),remove,added
        finally:
            if not accepted:
                fresh=set(trial.added)
                for t in list(board.GetTracks()):
                    if t.m_Uuid.AsString() in fresh:
                        board.Delete(t)


def join(board, roles, allowed, deferred, deadline, cfg):
    """Bind the physical pin reservation to the certified CAD model after
    any collector permutation. No pin or target can be substituted here.
    """
    plans=cfg.get('trunk_plans', ())
    if not plans or board.GetCopperLayerCount()!=2:
        return
    chip=board.FindFootprintByReference('U_MCU')
    if not chip:
        return
    pads={p.GetNumber():p for p in chip.Pads() if p.GetNumber()}
    contacts={g:pads[number] for g,number in cfg['mcu_gpio_pads'].items() if number in pads}
    pins={p.GetNetname():xy(p.GetPosition()) for p in contacts.values()}
    items={t.m_Uuid.AsString():t for t in board.GetTracks()}
    allowed={u for u in allowed if u in items and not items[u].IsLocked()
             and items[u].GetClass() in ('PCB_TRACK','PCB_VIA')}
    columns=[dict(net=t.GetNetname(),start=xy(t.GetStart()),end=xy(t.GetEnd()),layer=t.GetLayer(),
                  width=t.GetWidth(),**{'class':'PCB_TRACK'}) for u,t in items.items()
             if roles.get(u)=='column_access' and t.GetClass()=='PCB_TRACK']
    turns=list(banks(xy(chip.GetPosition()),pins,columns))
    for plan in plans:
        if monotonic()>=deadline:
            break
        if not set(plan['row_gpios']) <= set(cfg['layout']['gpio']['rows']):
            continue
        planned={contacts[g].GetNetname() for g in plan['column_gpios'] if g in contacts}
        pair=[(contacts[g].GetNetname(),xy(contacts[g].GetPosition())) for g in plan['row_gpios']]
        for bank in turns:
            if (bank.layer!=chip.GetLayer() or not set(bank.nets)<=planned
                    or [bank.frame.sx,bank.frame.sy]!=plan['direction']
                    or abs(bank.pitch-plan['pitch_nm'])>2):
                continue
            result=_pair(board,items,roles,allowed,deferred,deadline,bank,pair,plan)
            if result:
                result[0]['reservation']=plan
                return result
