"""Fit a shared second bend from field contacts back to the controller."""
from math import dist
from time import monotonic

from smilepcb.native_worker import p
from .cross_bank_native import FACES, _lead
from .field_gate import cross_back, fan_back
from .grid_search import plan_path, valid_plan
from .local_router import LocalRouter, vec, xy
from .rgb_templates import simple_chain
from .polish_geometry import valid_shape
from .trunk_native import _install, _tail


def _column(bank, board, items, columns, window):
    """Only retire a returning hairpin up to its first layer transition."""
    name = window['column']
    chip = board.FindFootprintByReference('U_MCU')
    pins = [xy(q.GetPosition()) for q in chip.Pads() if q.GetNetname()==name]
    if len(pins)!=1:
        return
    movable = {u for u in columns if items[u].GetNetname()==name}
    fixed = [t for u,t in items.items() if u not in movable and t.GetNetname()==name]
    path, ids = _lead(items, movable, fixed, pins[0], bank.layer)
    local = bank.frame.local
    # Keep the first horizontal escape. Stop at the next actual opposite
    # face vertex, including its remaining connection to the field.
    first = next((i for i in range(len(ids)) if path[i][0]!=path[i+1][0]), None)
    if first is None or first<3 or first+2>=len(path):
        return
    start = local(path[1][1])
    x,y = local(path[first][1])
    z,end = local(path[first+2][1])
    lo,hi = window['x_nm']
    if (start[0]-start[1]!=bank.inner[0] or x<=start[0]+4*bank.pitch or x!=z or not lo<=x<=hi or
            not y<end<window['y_nm'] or path[first+2][0]==bank.layer):
        return
    if max(local(q)[0] for _,q in path[:first]) < x+2*bank.pitch:
        return
    if any(items[u].GetClass()=='PCB_TRACK' and items[u].GetWidth()!=bank.width
           for u in ids[1:first+2]):
        return
    return x,y,set(ids[1:first+2]),path[1][1],path[first+2][1]


def _crossing(items, board, allowed, roles, blockers, width):
    """Only an owned, simple two-LED connection may yield the corridor."""
    if not blockers or not blockers<=allowed:
        return
    net = items[min(blockers)].GetNetname()
    if not net.startswith('RGB_'):
        return
    ids = {u for u,t in items.items() if t.GetNetname()==net}
    if not ids<=allowed or not blockers<=ids or ids & roles.keys():
        return
    pads = sorted((fp.GetReference(),fp.GetLayer(),xy(q.GetPosition()))
                  for fp in board.GetFootprints() for q in fp.Pads() if q.GetNetname()==net)
    if (len(pads)!=2 or pads[0][0]==pads[1][0] or pads[0][1]!=pads[1][1]
            or not all(ref.startswith('LED') for ref,_,_ in pads)):
        return
    parts=[]
    for u in ids:
        t=items[u]
        parts.append({'class':t.GetClass(), 'start':xy(t.GetStart()),'end':xy(t.GetEnd()),
                      'layer':t.GetLayer(),'width':t.GetWidth() if t.GetClass()=='PCB_TRACK' else None,
                      'locked':t.IsLocked()})
    info=simple_chain(parts,pads[0][1:],pads[1][1:],FACES)
    if info and info[0]==width:
        return net,ids,pads[0][1],sorted(q for _,_,q in pads),info[1]


def _restore_rgb(router, crossing):
    net,_,face,points,limit=crossing
    router.grid_step=max(1,router.track_width*5//3)
    router.search_budget_s=1.5
    router.search_expansion_limit=6000
    router.via_cost_nm=round(limit)
    result=plan_path(router,*points,face,face,net)
    if not result or result[1]:
        return False
    if sum(dist(a,z) for _,path in result[0] for a,z in zip(path,path[1:]))>limit:
        return False
    return _install(router,*result,net,None,{})


def _windows(bank, board, items, columns, plan):
    pch=bank.pitch
    by_net={w['column']:w for w in plan['field_windows']}
    window=by_net.get(bank.nets[0])
    if not window:
        return
    if plan['outside']:
        # The far pair can cross behind the bank. Work back from the
        # through corridor to two staggered transition points.
        for retreat in range(5):
            x=bank.outer[0]+plan['offsets_nm'][0]+bank.outer[2]-pch-retreat*pch//2
            if window['x_nm'][0]<=x and x+pch<=window['x_nm'][1]:
                yield list(cross_back(x,pch,bank.outer[0])), None, window
    else:
        col=_column(bank,board,items,columns,window)
        if col:
            yield list(fan_back(col[0],pch,bank.inner[0])),col,window


def fit(board,items,roles,allowed,deferred,deadline,b,names,leads,plan,columns,initial,heads,slide):
    """Stage both rows, the affected column and any displaced LED as one edit."""
    other=next(f for f in FACES if f!=b.layer)
    local,world=b.frame.local,b.frame.world
    windows=_windows(b,board,items,columns,plan)
    if not all(q[2] for q in leads):
        return
    skip=set().union(*(set(q[1]) for q in leads))
    for gates,col,window in windows:
        if monotonic()>=deadline:
            return
        anchor=col[1] if col else window['y_nm']
        limit=min(anchor,min(t[0][1] for l in leads for t in l[2])-2*b.pitch)
        if limit-max(y for x,y in gates)<6*b.pitch:
            continue
        links=[]
        remove=set(slide[1] if slide else ())
        if slide:
            links.append((slide[0],slide[2],[slide[3]],'column_access'))
        through_y=gates[0][1] if col else gates[-1][1]
        if col:
            site=world(gates.pop(0))
            remove.update(col[2])
            links.append((b.nets[0],[(b.layer,[col[3],site]),(other,[site,col[4]])],
                          [site],'column_access'))
        tails=[]
        for n,h,(x,y) in zip(names,heads,gates):
            site=world((x-y+through_y,through_y))
            end=world((x,limit))
            head=h[3][-1][1][:-1]
            a,z=local(head[-1])
            if x-a!=y-z or through_y-z<4*b.pitch:
                break
            poses=[site,world((x,y)),end] if y!=through_y else [site,end]
            legs=h[3][:-1]+[(b.layer,head+[site]),(other,poses)]
            links.append((n,legs,h[4][:-1]+[site],'row_access'))
            tails.append((h[0],0,0,[],[end]))
        if len(tails)!=2:
            continue
        blockers={u for n,legs,_,_ in links for f,path in legs if f==other
                  for a,z in zip(path,path[1:]) for u in
                  initial.collisions(p.SHAPE_SEGMENT(vec(a),vec(z),b.width),f,n)}-remove
        rgb=None
        if blockers:
            rgb=_crossing(items,board,allowed,roles,blockers,b.width)
            if not rgb:
                continue
            remove.update(rgb[1])
        def index(ignore):
            return LocalRouter(board,compact=True,track_width_nm=b.width,ignored_copper=ignore,
                               deadline=deadline,deferred_zone_ids=deferred)
        trial=index(skip|remove)
        added={}
        accepted=False
        try:
            if not all(_install(trial,legs,vs,n,role,added) for n,legs,vs,role in links):
                continue
            paths=[]
            vias=[]
            for n,h,lead,link in zip(names,tails,leads,links[-2:]):
                sol=_tail(b,lead,h,n,trial)
                if not sol:
                    break
                j,legs,vs=sol
                if (legs and legs[0][0]==other and len(legs[0][1])>1
                        and not valid_shape(link[1][-1][1][-2:]+legs[0][1][1:2])):
                    break
                if not _install(trial,legs,vs,n,'row_access',added):
                    break
                remove.update(lead[1][h[0]:j])
                # Reinsert surviving tails before routing a sibling. A
                # final recheck alone would reject an avoidable collision.
                for uid in lead[1][:h[0]]+lead[1][j:]:
                    trial.index(items[uid])
                paths.append(link[1]+legs)
                vias.append(link[2]+vs)
            if len(paths)!=2 or (rgb and not _restore_rgb(trial,rgb)):
                continue
            # Recheck every new item against retained original copper,
            # including any portions of the original leads reused as tails.
            if monotonic()>=deadline:
                return
            check=index(remove|set(trial.added))
            if not all(valid_plan(check,legs,vs,n) for n,legs,vs,_ in links):
                continue
            if not all(valid_plan(check,legs,vs,n) for n,legs,vs in zip(names,paths,vias)):
                continue
            if rgb:
                route=[(t.GetLayer(),[xy(t.GetStart()),xy(t.GetEnd())]) for t in board.GetTracks()
                       if t.GetNetname()==rgb[0] and t.m_Uuid.AsString() in trial.added]
                if not route or not valid_plan(check,route,[],rgb[0]):
                    continue
            if monotonic()>=deadline:
                return
            for u in remove:
                board.Delete(items[u])
            accepted=True
            return dict(nets=list(b.nets),pitch_nm=b.pitch,joined_rows=names,
                        paths=paths,vias=vias,slid=slide[0] if slide else None,
                        field_gate=dict(window=window,rows_nm=gates,end_nm=limit,
                                        column=b.nets[0] if col else None,
                                        rgb=rgb[0] if rgb else None)), remove, added
        finally:
            if not accepted:
                fresh=set(trial.added)
                for t in list(board.GetTracks()):
                    if t.m_Uuid.AsString() in fresh:
                        board.Delete(t)
