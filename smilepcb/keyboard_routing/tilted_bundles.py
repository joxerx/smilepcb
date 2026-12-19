"""Finite offset lanes along fixed, rotated rows. Coordinates are native nm."""
from collections import defaultdict
from dataclasses import dataclass
from itertools import product
from math import dist, hypot, sqrt, cos, radians
from statistics import median

MM = 1_000_000
NEAR = cos(radians(16))
PARALLEL = cos(radians(.01))
CLOSE = .81 * MM


def sub(b, a):
    return b[0]-a[0], b[1]-a[1]


def dot(a, b):
    return a[0]*b[0]+a[1]*b[1]


def unit(a, b):
    x, y = sub(b, a)
    length = hypot(x, y)
    return x/length, y/length


def edges(path):
    return zip(path, path[1:])


def offset(q, u, t):
    return round(q[0]+u[0]*t), round(q[1]+u[1]*t)


def relation(a, b, c, d):
    """Absolute direction cosine, shared projection and closest lateral distance."""
    u = unit(a, b)
    v = -u[1], u[0]
    cosine = abs(dot(u, unit(c, d)))
    if cosine < NEAR:
        return 0, 0, 0
    (x, y), (z, w) = sorted((dot(sub(q, a), u), dot(sub(q, a), v)) for q in (c, d))
    lo, hi = max(0, x), min(dist(a, b), z)
    gap = min(abs(y+(s-x)*(w-y)/(z-x)) for s in (lo, hi))
    return cosine, hi-lo, gap


@dataclass(frozen=True)
class Guide:
    net: str
    layer: int
    a: tuple
    b: tuple
    lead: tuple = None

    def frame(self):
        u = unit(self.a, self.b)
        return u, (-u[1], u[0])


def guides(field):
    """Only take directions proven by the saved pair of rotated terminals."""
    segments = []
    ends = defaultdict(list)
    for uid in field.get('frame_pads', {}):
        t = field['tracks'][uid]
        if field['roles'][uid] != 'row_link' or t['class'] != 'PCB_TRACK':
            continue
        a, b = tuple(t['start']), tuple(t['end'])
        key = t['net'], t['layer']
        ends[key, a].append(b)
        ends[key, b].append(a)
        if dist(a, b) >= 4*MM:
            segments.append((key, min(a,b), max(a,b)))
    for key, a, b in sorted(segments):
        yield Guide(*key, a, b)
        # A miter uses the exact incoming 45 degree leg of the same row.
        for start, end in ((a,b), (b,a)):
            for q in sorted(ends[key, start]):
                if abs(dot(unit(q, start), unit(start, end))-sqrt(.5)) < 1e-5:
                    yield Guide(*key, start, end, q)


def groups(guide, chains):
    """Use one seed per carrier and expand across adjacent parallel lanes."""
    u, v = guide.frame()
    seeds = []
    for chain in chains:
        if chain['layer'] != guide.layer:
            continue
        best = None
        for k, (a, b) in enumerate(edges(chain['path'])):
            if dist(a, b) < 3*MM:
                continue
            cosine, run, gap = relation(guide.a, guide.b, a, b)
            if cosine >= PARALLEL or run < 3*MM or gap > 3*MM:
                continue
            if best is None or run > best[0]:
                best = run, k, a, b
        if best is None:
            continue
        run, k, a, b = best
        if dot(sub(b, a), u) < 0:
            chain = dict(chain, path=chain['path'][::-1], ids=chain['ids'][::-1])
            k = len(chain['ids'])-1-k
            a, b = b, a
        height = (dot(sub(a,guide.a),v)+dot(sub(b,guide.a),v))/2
        seeds.append((height, chain, k, a, b))
    while seeds:
        group = [seeds.pop()]
        for _, _, _, a, b in group:
            for peer in seeds[:]:
                cosine, run, gap = relation(a,b,*peer[-2:])
                if cosine >= PARALLEL and run >= 2*MM and gap <= CLOSE:
                    group.append(peer)
                    seeds.remove(peer)
        if len({s[1]['net'] for s in group}) != len(group):
            continue
        if min(s[0] for s in group)*max(s[0] for s in group) <= 0:
            continue
        yield sorted(group, key=lambda s: abs(s[0]))


def _entry(points, guide, lane, *, reverse=False, terminal=False):
    """Extend an existing entry ray or join the lane at a free terminal."""
    u, v = guide.frame()
    if reverse:
        u = -u[0], -u[1]
    a = points[0]
    h = lane-dot(sub(a,guide.a),v)
    if abs(h) < 3 and not (guide.lead and not reverse):
        yield [a]
        return
    ray = unit(a,points[1])
    if guide.lead and not reverse:
        w = unit(guide.lead,guide.a)
        normal = -w[1], w[0]
        if dot(ray,u) < NEAR or abs(dot(ray,normal)) < .1:
            return
        t = (lane-dot(sub(a,guide.a),normal))/dot(ray,normal)
        if t < .3*MM or t > dist(*points[:2])+2*MM:
            return
        corner = offset(guide.a, v, lane)
        miter = offset(corner, u, (lane-dot(sub(corner,guide.a),normal))/dot(u,normal))
        first = offset(a,ray,t)
        if dot(sub(miter,first),w) > MM and dot(sub(first,guide.lead),w) >= -2*MM:
            yield [a,first,miter]
        return
    if .48 < dot(ray,u) < .92:
        t = h/dot(ray,v)
        if .3*MM < t < 18*MM:
            yield [a,offset(a,ray,t)]
    if terminal and abs(h) >= .22*MM:
        yield [a,offset(offset(a,v,h),u,abs(h))]


def _moves(seed, guide, lane):
    _, chain, k, _, _ = seed
    u, v = guide.frame()
    path = chain['path']
    first, last = k, k+1
    # Keep both ends within the local corridor. A skipped branch, pad or via
    # would already terminate the chain at extraction.
    while first and dot(sub(path[first],path[first-1]),u) > 0:
        if dot(sub(guide.a,path[first]),u) > 18*MM:
            break
        first -= 1
    while last+1 < len(path) and dot(sub(path[last+1],path[last]),u) > 0:
        if dot(sub(path[last],guide.b),u) > 18*MM:
            break
        last += 1
    # A short pad entry can run against the projection of the main rail.
    if first==1 and dist(path[0],path[1])<MM:
        first=0
    if last==len(path)-2 and dist(path[-2],path[-1])<MM:
        last+=1
    starts = [(i,p) for i in range(first,k+1)
              for p in _entry(path[i:i+2],guide,lane,terminal=i==0)]
    ends = [(j,p) for j in range(k+1,last+1)
            for p in _entry(path[j-1:j+1][::-1],guide,lane,reverse=True,terminal=j==len(path)-1)]
    for (i,left),(j,right) in product(starts,ends):
        if dot(sub(right[-1],left[-1]),u) <= 0:
            continue
        cosine, run, _ = relation(guide.a,guide.b,left[-1],right[-1])
        if cosine < PARALLEL or run < 3*MM or run < .5*dist(left[-1],right[-1]):
            continue
        old, new = path[i:j+1], left+right[::-1]
        if len(new)>len(old) or any(abs(dot(sub(q,guide.a),v)-lane)>6*MM
                                    for q in old[1:-1] if dot(sub(q,guide.a),u)>0):
            continue
        saved = sum(dist(a,b) for a,b in edges(old))-sum(dist(a,b) for a,b in edges(new))
        # Trading a small fraction of a long shared run for a true diagonal
        # is preferable to keeping a board-axis staircase.
        if saved < -min(.65*MM,.06*run):
            continue
        extra = dist(left[1],left[2]) if guide.lead else 0
        merit = run + extra + .55*saved + .55*MM*(len(old)-len(new))
        yield merit, dict(chain, path=old, ids=chain['ids'][i:j], new=new, run=round(run))


def proposals(guide, group):
    """Jointly sample one base offset and pitch, with exact events at terminals."""
    separation = [relation(*a[-2:], *b[-2:])[2] for a,b in zip(group,group[1:])]
    step = median(separation) if separation else .5*MM
    sign = 1 if group[0][0]>0 else -1
    _, v = guide.frame()
    for pitch in sorted({round(step),500000,550000,600000} if len(group)>1 else {500000}):
        bases = {350000,400000,500000,600000,700000,800000,1000000,1200000}
        for pos,(_,chain,*_) in enumerate(group):
            for q in (chain['path'][0],chain['path'][-1]):
                value = round(sign*dot(sub(q,guide.a),v)-pos*pitch)
                if 320000 <= value <= 3*MM:
                    bases.add(value)
        for base in sorted(bases):
            choices = []
            for pos,seed in enumerate(group):
                moves = sorted(_moves(seed,guide,sign*(base+pitch*pos)),key=lambda x:-x[0])
                if not moves:
                    break
                choices.append(moves[:2] if len(group)>1 else moves[:6])
            else:
                # Bound the joint search independently of the number of lanes.
                for pick in range(max(map(len,choices))):
                    bundle = [opts[min(pick,len(opts)-1)] for opts in choices]
                    score = sum(s for s,_ in bundle)-2*abs(base-500000)-abs(pitch-step)
                    yield score, [m for _,m in bundle], base, pitch


def _screened(a,b,c,d,separators):
    """A retained row must separate the two legs across their entire overlap."""
    u = unit(a,b)
    v = -u[1],u[0]
    def local(p,q):
        return sorted((dot(sub(t,a),u), dot(sub(t,a),v)) for t in (p,q))
    (x,y),(z,w) = local(c,d)
    lo,hi = max(x,0),min(z,dist(a,b))
    for p,q in separators:
        (s,h),(t,k) = local(p,q)
        if s>lo or t<hi or abs(k-h) > 10:
            continue
        def between(r):
            rail = h+(r-s)*(k-h)/(t-s)
            peer = y+(r-x)*(w-y)/(z-x)
            return min(0,peer)<rail<max(0,peer)
        if h*k>0 and between(lo) and between(hi):
            return True
    return False


def preserves_pairs(moves, static, *, separators=(), keep_long=False):
    """Do not spend existing close parallel runs or create a new narrow wedge."""
    bridge = any(m.get('via_bridge') for m in moves)
    def measure(key):
        totals = defaultdict(float)
        for i, m in enumerate(moves):
            peers = [(n, a, b) for n,a,b in static if n != m['net']]
            for other in moves[:i]:
                peers.extend((other['net'],a,b) for a,b in edges(other[key]))
            for a,b in edges(m[key]):
                for n,c,d in peers:
                    if (max(c[0],d[0])+3*MM < min(a[0],b[0]) or min(c[0],d[0])-3*MM > max(a[0],b[0])
                        or max(c[1],d[1])+3*MM < min(a[1],b[1]) or min(c[1],d[1])-3*MM > max(a[1],b[1])):
                        continue
                    cosine, run, gap = relation(a,b,c,d)
                    if cosine >= PARALLEL and run > 0:
                        if keep_long and gap <= 3*MM:
                            totals[m['net'], n, 'near_parallel'] += run
                        if gap <= CLOSE:
                            totals[m['net'],n,'close'] += run
                            if bridge and run >= 5*MM:
                                totals[m['net'],n,'long'] += run
                    elif NEAR <= cosine < PARALLEL and run>=1.5*MM and gap<3*MM:
                        if not (separators and run<5*MM and gap>2*MM
                                and _screened(a,b,c,d,separators)):
                            totals[m['net'],n,'wedge'] -= run
        return totals
    old, new = measure('path'), measure('new')
    for k in old.keys() | new.keys():
        # A fixed via pair can trade a short diagonal lead for a parallel
        # middle. Keep long runs and all existing substantial contacts.
        if k[-1] == 'near_parallel':
            if old[k] >= 7*MM and new[k] + 1000 < old[k]:
                return False
        elif bridge and k[-1]=='close':
            if new[k] + MM < old[k] or new[k] + 1000 < min(old[k], 2*MM):
                return False
        elif new[k]+1000 < old[k]:
            return False
    return True
