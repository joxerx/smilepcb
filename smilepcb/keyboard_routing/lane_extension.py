"""Continue a tilted corridor through the next two bends.

The old straight is replaced in a three-leg window with fixed outer ends.
At a dense straight bank, prefer changing the incoming row over rotating
the whole bank. All coordinates and projected distances are in native nm.
"""
from collections import defaultdict
from math import dist

from .tilted_bundles import (MM, CLOSE, NEAR, PARALLEL, dot, sub, unit, offset,
                             relation, edges, guides)


def _windows(tracks, movable):
    """Fixed outer endpoints. Do not slide a T, via junction or width change."""
    ends = defaultdict(list)
    for uid, t in tracks.items():
        for q in (t['start'], t['end']):
            face = None if t['class']=='PCB_VIA' else t['layer']
            ends[t['net'], face, tuple(q)].append(uid)

    def arm(q, uid, t):
        if ends.get((t['net'], None, q)):
            return
        at = ends[t['net'], t['layer'], q]
        if len(at)!=2:
            return
        other = at[0] if at[1]==uid else at[1]
        if other not in movable or tracks[other]['width']!=t['width']:
            return
        edge = tracks[other]
        return other, tuple(edge['end'] if tuple(edge['start'])==q else edge['start'])

    for uid in sorted(movable):
        t = tracks[uid]
        b, c = tuple(t['start']), tuple(t['end'])
        if dist(b,c)<6*MM:
            continue
        left, right = arm(b,uid,t), arm(c,uid,t)
        if left and right and len({left[1],b,c,right[1]})==4:
            yield dict(net=t['net'], layer=t['layer'], width=t['width'],
                       ids=[left[0],uid,right[0]], path=[left[1],b,c,right[1]])


def _centers(ref, windows):
    u,v = ref.frame()
    for window in windows:
        if window['layer']!=ref.layer:
            continue
        a,b,c,d = window['path']
        cosine,run,gap = relation(b,c,ref.a,ref.b)
        if not NEAR <= cosine < PARALLEL or run < 6*MM or gap > 3*MM:
            continue
        if dot(sub(c,b),u)<0:
            window = dict(window, path=window['path'][::-1], ids=window['ids'][::-1])
            a,b,c,d = window['path']
        if not all(.45 < dot(unit(p,q),u) < .92 for p,q in [(a,b),(c,d)]):
            continue
        h1,h2 = (dot(sub(x,ref.a),v) for x in (b,c))
        if h1*h2>0:
            yield (h1+h2)/2,window


def _lanes(ref, windows):
    seeds = sorted(_centers(ref,windows),key=lambda s:(s[0],s[1]['net'],s[1]['path']))
    while seeds:
        group = [seeds.pop(0)]
        for height,lane in group:
            for peer in seeds[:]:
                level,other = peer
                if height*level<=0 or lane['net']==other['net']:
                    continue
                cosine,run,gap = relation(*lane['path'][1:3],*other['path'][1:3])
                if cosine>=PARALLEL and run>3*MM and gap<1.6*MM:
                    group.append(peer)
                    seeds.remove(peer)
        if len({s['net'] for _,s in group})==len(group):
            yield sorted(group,key=lambda s:abs(s[0]))


def _fit(window, ref, lane, alternate=False):
    u,v = ref.frame()
    a,b,c,d = window['path']
    result = []
    for origin,elbow in ((a,b),(d,c)):
        ray = unit(origin,elbow)
        along = (lane-dot(sub(origin,ref.a),v))/dot(v,ray)
        if along<.3*MM or abs(along-dist(origin,elbow))>5*MM:
            return
        result.append(offset(origin,ray,along))
    start,end = result
    if alternate:
        # End the new leg on a 45 in the same frame as the reference,
        # when continuing the original ray would cut through its bend.
        h = lane-dot(sub(d,ref.a),v)
        if abs(h)<.22*MM:
            return
        end = offset(offset(d,v,h),u,-abs(h))
    if dot(sub(end,start),u)<4*MM:
        return
    cosine,run,gap = relation(start,end,ref.a,ref.b)
    if cosine<PARALLEL or run < .8*relation(b,c,ref.a,ref.b)[1]:
        return
    path = [a,start,end,d]
    delta = sum(dist(*e) for e in edges(path))-sum(dist(*e) for e in edges(window['path']))
    if delta>1.5*MM:
        return
    return dict(window,new=path,run=run,delta=delta)


def continuations(field, tracks, movable):
    windows = list(_windows(tracks,movable))
    via_points = {(t['net'],tuple(t['start'])) for t in tracks.values() if t['class']=='PCB_VIA'}
    for ref in guides(field):
        if ref.lead:
            continue
        for group in _lanes(ref,windows):
            sign = 1 if group[0][0]>0 else -1
            # Include the incumbent normal spacing, even off the trial grid.
            pitches = {500000}
            if len(group)>1:
                pitches.update(range(600000, 900001, 100000))
                old_step = round(abs(group[-1][0]-group[0][0])/(len(group)-1))
                if 320000<=old_step<=CLOSE:
                    pitches.add(old_step)
            if len(group)==1:
                window = group[0][1]
                for h,peer in _terminal_peer(ref,window,tracks,movable,via_points):
                    if sign*h<=0:
                        continue
                    for step in (500000,600000,700000,750000,800000):
                        m = _fit(window,ref,h+sign*step)
                        if m:
                            yield m['run'],[m,peer],ref,round(abs(h)),step
            for pitch in sorted(pitches):
                for base in (350000,400000,500000,600000,700000,800000,900000,
                             1000000,1200000,1500000,1800000,2000000):
                    for alternate in (False,True):
                        moves = [_fit(w,ref,sign*(base+i*pitch),alternate) for i,(_,w) in enumerate(group)]
                        if all(moves):
                            score = sum(m['run']-.4*m['delta'] for m in moves)-2*abs(base-500000)-abs(pitch-500000)
                            yield score,moves,ref,base,pitch


def _terminal_peer(ref, window, tracks, movable, via_points):
    """Recognize a short via-to-via elbow next to the window's middle leg."""
    u,v = ref.frame()
    b,c = window['path'][1:3]
    for uid in movable:
        t = tracks[uid]
        if t['net']==window['net'] or t['layer']!=window['layer'] or t['start']==t['end']:
            continue
        p,q = tuple(t['start']),tuple(t['end'])
        cosine,run,gap = relation(b,c,p,q)
        if cosine<PARALLEL or run<2*MM or gap>.81*MM:
            continue
        for anchor,elbow in ((p,q),(q,p)):
            if (t['net'],anchor) not in via_points:
                continue
            for key in movable:
                s = tracks[key]
                if key==uid or s['net']!=t['net'] or s['layer']!=t['layer'] or s['width']!=t['width']:
                    continue
                ends = {tuple(s['start']),tuple(s['end'])}
                if elbow not in ends:
                    continue
                if len(ends)!=2:
                    continue
                target, = ends-{elbow}
                if (s['net'],target) not in via_points or dist(elbow,target)>2*MM:
                    continue
                if any(k not in (key,uid) and a['net']==t['net'] and
                       (a['layer']==t['layer'] or a['class']=='PCB_VIA') and
                       elbow in (tuple(a['start']),tuple(a['end'])) for k,a in tracks.items()):
                    continue
                # With both via centres fixed, take up the small transverse
                # difference at the far land with a single local diagonal.
                for start,end in ((anchor,target),(target,anchor)):
                    h = dot(sub(end,start),v)
                    length = dot(sub(end,start),u)
                    if abs(h)<.05*MM or abs(h)>.35*MM or abs(length)<2*MM:
                        continue
                    turn = offset(start,u,length-abs(h)*(1 if length>0 else -1))
                    peer = dict(net=t['net'], layer=t['layer'], width=t['width'], ids=[uid,key], via_bridge=True,
                                path=[anchor,elbow,target],new=[start,turn,end])
                    if start==target:
                        peer['new'].reverse()
                    yield dot(sub(start,ref.a),v),peer


def bank_approaches(field, tracks, movable):
    """At the edge of a cluster, let the last row span join a straight bank.

    Keep both tilted pad rays, the interior joints have no branches. Only
    the middle segment adopts the board axis of the longer fixed bank.
    """
    frames = field.get('frame_pads', {})
    rows = {u for u in frames.keys() & movable if field['roles'][u]=='row_link'}
    banks = [t for uid,t in tracks.items() if field['roles'].get(uid)=='column_access'
             and t['class']=='PCB_TRACK' and dist(t['start'],t['end']) >= 12*MM]
    for row in _windows(tracks,rows):
        if len({tuple(frames[u]) for u in row['ids']}) != 1:
            continue
        a,b,c,d = row['path']
        spans = defaultdict(list)
        for t in banks:
            if t['layer'] != row['layer']:
                continue
            p,q = t['start'],t['end']
            cosine,run,gap = relation(p,q,b,c)
            if not (NEAR<=cosine<PARALLEL and run>=6*MM and gap<4*MM):
                continue
            for axis in (0,1):
                if p[axis]==q[axis] and (b[axis]-p[axis])*(c[axis]-p[axis])>0:
                    spans[axis, 1 if p[axis]>b[axis] else -1].append((p[axis],t['net']))
        for (axis,sign),contacts in spans.items():
            rails = sorted(set(contacts))
            if len({n for y,n in rails})<3:
                continue
            if max(y-x for (x,_),(y,_) in zip(rails,rails[1:]))>CLOSE:
                continue
            pitch = (rails[-1][0]-rails[0][0])/(len(rails)-1)
            if pitch<row['width']:
                continue
            normal = (1,0) if axis==0 else (0,1)
            if min(abs(dot(unit(x,y),normal)) for x,y in ((a,b),(d,c))) < .5:
                continue
            for f in (0,.25,.5,.75,1):
                height = round(b[axis]+(c[axis]-b[axis])*f)
                ends = []
                for p,q in ((a,b),(d,c)):
                    ray = unit(p,q)
                    length = (height-p[axis])/ray[axis]
                    if length<MM:
                        break
                    ends.append(offset(p,ray,length))
                if len(ends)!=2 or dist(*ends)<.8*dist(b,c):
                    continue
                path = [a,*ends,d]
                if any(dot(unit(p,q),unit(q,r))<-.00001 for p,q,r in zip(path,path[1:],path[2:])):
                    continue
                saved = sum(dist(*e) for e in edges(row['path']))-sum(dist(*e) for e in edges(path))
                if saved >= 0:
                    yield saved, dict(row,new=path), [n for y,n in rails]


def companions(row, links):
    """Offer the same axis to a nearby short LED escape with fixed ends."""
    from .polish_geometry import octile, shape_score
    b,c = row['path'][1:3]
    x,y = row['new'][1:3]
    for link in links:
        path = link['path']
        if (link['layer']!=row['layer'] or not 2<=len(link['ids'])<=4
                or len(path)!=len(link['ids'])+1 or shape_score(path,0)>8*MM):
            continue
        def follows(a,b,legs):
            for p,q in edges(legs):
                cosine,run,gap = relation(a,b,p,q)
                if cosine>=PARALLEL and run>=2*MM and gap<3*MM:
                    return True
            return False
        if not follows(b,c,path):
            continue
        for new in octile(path[0],path[-1]):
            if follows(x,y,new) and shape_score(new,link['width'])<=shape_score(path,link['width']):
                yield dict(link,new=new)
