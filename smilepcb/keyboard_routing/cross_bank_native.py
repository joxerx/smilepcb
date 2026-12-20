"""On a disposable board, add one pad-bank feeder to a neighbouring turn."""
from collections import defaultdict
from math import dist
import time

from smilepcb.native_worker import p
from .bank_reflow import nodes
from .cross_bank import banks, entry_paths, exits
from .grid_search import valid_plan
from .local_router import LocalRouter, xy, vec
from .polish_geometry import valid_shape, shape_score

FACES=(p.F_Cu,p.B_Cu)


def _lead(items, allowed, contacts, pin, face):
    """Stop at a retained trunk or via, never follow branches into the field."""
    adj=defaultdict(list)
    for u in allowed:
        a,b=nodes(items[u])
        adj[a].append((u,b))
        adj[b].append((u,a))
    path=[(face,pin)]
    ids=[]
    while len(path)<64:
        choices=[(u,q) for u,q in adj[path[-1]] if u not in ids]
        if len(choices)!=1:
            break
        u,q=choices[0]
        if q in path:
            return [],[]
        path.append(q)
        ids.append(u)
        if any(t.IsOnLayer(q[0]) and t.HitTest(vec(q[1])) for t in contacts):
            break
    return path,ids


def _window(b, path, ids, contacts, outside, *, short=False):
    # Reuse an existing bridge when available. Otherwise allow a row to
    # land anywhere on the same continuous, fixed horizontal trunk.
    via=[i for i in range(len(ids)) if path[i][0]!=path[i+1][0]]
    loc=b.frame.local
    i=0
    if outside:
        if not via:
            return
        i=via[0]+1
        if path[i][0]==b.layer:
            return
        # Keep the inner escape through its turns, beginning the splice at
        # the start of the first long diagonal.
        for j in range(i,len(ids)):
            a,z=loc(path[j][1]),loc(path[j+1][1])
            if path[j+1][0]!=path[i][0]:
                break
            if z[0]-a[0]==z[1]-a[1] and z[0]-a[0]>3*b.pitch:
                i=j
                break
    other=next(f for f in FACES if f!=b.layer)
    start_x=loc(path[i][1])[0]
    for j in via:
        if j<=i or path[j][0]!=other:
            continue
        target=loc(path[j][1])
        if target[1]>b.inner[2] and target[0]>loc(path[i][1])[0]:
            if short:
                # The outgoing face may be blocked past the first bridge.
                # Retain that bridge and land at the nearest existing elbow.
                for end in range(i+1,j):
                    t=loc(path[end][1])
                    if (path[end][0]==b.layer and t[1]>b.inner[2]+2*b.pitch and t[0]>start_x
                            and t[0]==loc(path[end+1][1])[0] and t[1]<loc(path[end+1][1])[1]):
                        return i,end,t,t[0]
                return
            return i,j,target,None
    if short or path[-1][0]!=b.layer or outside:
        return
    for t in contacts:
        if t.GetClass()!='PCB_TRACK' or t.GetLayer()!=b.layer or not t.HitTest(vec(path[-1][1])):
            continue
        a,z=sorted([loc(xy(t.GetStart())),loc(xy(t.GetEnd()))])
        if a[1]==z[1] and a[1]>b.inner[2] and z[0]-a[0]>8*b.pitch:
            return i,len(ids),a,z[0]


def _sliding_vias(items, columns, bank):
    """A bridge across the mouth of a bank can slide on its own straight line."""
    adj=defaultdict(list)
    for u in sorted(columns):
        t=items[u]
        if t.GetClass()=='PCB_TRACK':
            for face,q in nodes(t):
                adj[t.GetNetname(),q].append((u,face))
    for u in sorted(columns):
        t=items[u]
        if t.GetClass()!='PCB_VIA':
            continue
        net,q=t.GetNetname(),xy(t.GetPosition())
        arms=adj[net,q]
        if len(arms)!=2 or {face for _,face in arms}!=set(FACES):
            continue
        ends={face:next(x for _,x in nodes(items[v]) if x!=q) for v,face in arms}
        a=ends[bank.layer]
        z=ends[next(f for f in FACES if f!=bank.layer)]
        dx,dy=a[0]-q[0],a[1]-q[1]
        if not dx or abs(dx)!=abs(dy) or (q[0]-z[0])*dy!=(q[1]-z[1])*dx:
            continue
        if (q[0]-z[0])*dx<=0:
            continue
        yield net,{u}|{v for v,_ in arms},ends,q


def _bridge(router,items,blocked,columns,b,head,n):
    if not blocked:
        return ()
    for net,ids,ends,q in _sliding_vias(items,columns,b):
        if not blocked<=ids:
            continue
        via=next(items[u] for u in ids if items[u].GetClass()=='PCB_VIA')
        if (via.GetWidth(p.F_Cu)!=router.via_width or via.GetDrillValue()!=router.drill
            or any(items[u].GetWidth()!=b.width for u in ids if items[u].GetClass()=='PCB_TRACK')):
            continue
        z=ends[b.layer]
        for step in range(b.pitch, min(abs(z[0]-q[0]), 8*b.pitch), b.pitch):
            site=tuple(v+(step if w>v else -step) for v,w in zip(q,z))
            legs=[(f,[a,site]) for f,a in ends.items()]
            if not router.via_clear(site,net):
                continue
            # Only the layer transition moves. Both segments stay on their
            # common line and the extended arm must clear foreign copper.
            if not valid_plan(router,legs,[site],net):
                continue
            from .bundle_geometry import _distance
            gap=max(router.minimum_clearance,router.net_clearances.get(n,0),router.net_clearances.get(net,0))
            if all(_distance(x,y,site,z)>=gap+b.width and
                   _distance(x,y,site,site)>=gap+(b.width+router.via_width)/2 for x,y in zip(head,head[1:])):
                return net,ids,legs,site
    return None


def _candidates(board,items,field,allowed,bank,net,pin,face,outside,router,deadline,short=False):
    b=bank
    world=b.frame.world
    other=next(f for f in FACES if f!=b.layer)
    access={u for u in allowed if field.get(u)=='row_access' and items[u].GetNetname()==net}
    contacts=[t for u,t in items.items() if u not in access and t.GetNetname()==net]
    path,ids=_lead(items,access,contacts,pin,face)
    if not ids:
        return
    trunks=[t for t in contacts if field.get(t.m_Uuid.AsString())=='row_trunk']
    win=_window(b,path,ids,trunks,outside,short=short)
    if not win:
        return
    i,j,target,right=win
    remove=set(ids[i:j])
    if not remove or any(items[u].GetClass()=='PCB_TRACK' and items[u].GetWidth()!=b.width for u in remove):
        return
    start=b.frame.local(path[i][1])
    columns={u for u in allowed if field.get(u)=='column_access'}
    old=sum(dist(path[k][1],path[k+1][1]) for k in range(i,j))
    hops=sum(path[k][0]!=path[k+1][0] for k in range(i,j))
    for approach,last,common in entry_paths(b,start,outside):
        if time.monotonic()>=deadline:
            return
        turn=approach[-1]
        head=list(map(world,([turn] if outside else approach)+[last]))
        blocked={u for a,z in zip(head,head[1:]) for u in
                 router.collisions(p.SHAPE_SEGMENT(vec(a),vec(z),b.width),b.layer,net)}
        if not blocked<=columns:
            continue
        slide=_bridge(router,items,blocked,columns,b,head,net)
        if slide is None:
            continue
        if outside:
            if not router.via_clear(world(turn),net):
                continue
            initial=[(other,list(map(world,approach)))]
            if not valid_plan(router,initial,[],net):
                continue
        else:
            initial=[]
        if not router.via_clear(world(last),net):
            continue
        # Fixed destinations on the return face or a new tap on a row.
        if right is None or short:
            targets=[target]
        else:
            targets=[(last[0]+delta*b.pitch,target[1]) for delta in (0,-1,1,-2,2,-3,3)
                     if target[0]+b.pitch<last[0]+delta*b.pitch<right-b.pitch]
        for stop in targets:
            for tail in exits(last,stop,b.pitch):
                if time.monotonic()>=deadline:
                    return
                if not valid_shape(tail) or min(map(dist,tail,tail[1:]))<b.width:
                    continue
                via=[world(last)]
                if outside:
                    via.insert(0,world(turn))
                if right is not None:
                    via.append(world(stop))
                end=list(map(world,tail))
                legs=initial+[(b.layer,head),(other,end)]
                length=sum(shape_score(q,0) for _,q in legs)
                if length-old>common+8*b.pitch or not valid_plan(router,[(other,end)],via,net):
                    continue
                score=common - (length-old)*.24 - b.pitch*(len(via)-hops+len(tail)*.35)
                yield score,legs,via,remove,slide,common,round(length-old)
                break


def extend(board,roles,allowed,deferred,deadline):
    items={t.m_Uuid.AsString():t for t in board.GetTracks()}
    allowed={u for u in allowed if u in items and not items[u].IsLocked()
             and items[u].GetClass() in ('PCB_TRACK','PCB_VIA')}
    columns=[dict(net=t.GetNetname(),start=xy(t.GetStart()),end=xy(t.GetEnd()),layer=t.GetLayer(),
                  width=t.GetWidth(),**{'class':'PCB_TRACK'}) for u,t in items.items()
             if roles.get(u)=='column_access' and t.GetClass()=='PCB_TRACK']
    if not columns or board.GetCopperLayerCount()!=2:
        return
    matrix={t.GetNetname() for u,t in items.items() if roles.get(u) in ('row_access','column_access')}
    chip=max(board.GetFootprints(),key=lambda fp:sum(q.GetNetname() in matrix for q in fp.Pads()))
    center=xy(chip.GetPosition())
    pins={q.GetNetname():xy(q.GetPosition()) for q in chip.Pads() if q.GetNetname() in matrix}
    if len(pins)<4:
        return
    choices=[]
    routers={}
    for b in banks(center,pins,columns):
        if b.layer!=chip.GetLayer() or time.monotonic()>=deadline:
            continue
        if b.width not in routers:
            routers[b.width]=LocalRouter(board,compact=True,track_width_nm=b.width,
                                         deadline=deadline,deferred_zone_ids=deferred)
        router=routers[b.width]
        for net,pin in sorted(pins.items()):
            x,y=b.frame.local(pin)
            if abs(y)<=abs(x) or time.monotonic()>=deadline:
                continue
            for short in ([False,True] if y>0 else [False]):
                options=list(_candidates(board,items,roles,allowed,b,net,pin,chip.GetLayer(),y<0,
                                         router,deadline,short))
                if options:
                    choices.extend((option,b,net) for option in options)
                    break
    for option,b,net in sorted(choices,key=lambda e:(-e[0][0],e[2],e[1].nets)):
        if time.monotonic()>=deadline:
            break
        score,legs,via,remove,slide,common,delta=option
        skip=remove|(slide[1] if slide else set())
        router=LocalRouter(board,compact=True,track_width_nm=b.width,ignored_copper=skip,
                            deadline=deadline,deferred_zone_ids=deferred)
        if not valid_plan(router,legs,via,net):
            continue
        added={}
        for name,kind,paths,holes in [(net,'row_access',legs,via)]+(
                [(slide[0],'column_access',slide[2],[slide[3]])] if slide else []):
            if not valid_plan(router,paths,holes,name):
                raise ValueError('Joint escape conflict')
            old=len(router.added)
            for layer,points in paths:
                router.add_path(points,layer,name)
            for pt in holes:
                router.add_via(pt,name)
            added.update({u:kind for u in router.added[old:]})
        for u in skip:
            board.Delete(items[u])
        return dict(nets=list(b.nets),joined=net,pitch_nm=b.pitch,shared_nm=common,
                    length_change_nm=delta,slid=slide[0] if slide else None,
                    paths=legs,vias=via),skip,added
