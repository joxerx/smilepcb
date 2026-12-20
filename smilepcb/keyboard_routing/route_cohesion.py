"""Whole-route spacing and continuity for generated two-layer keyboards.

All geometry uses nm. A member can have several neighbours but only its best
continuous support earns credit at each point. Both faces are scanned in full.
"""
from collections import defaultdict
from math import dist

from .bundle_turns import bundle_turns
from .parallel_neighbors import frame
from .role_quality import _runs
from .visual_geometry import UniformNeighbors

MM = 1_000_000
RUN = 2*MM
PREFERRED = 200_000
MAX_GAP = 600_000


def family(net):
    if net.startswith(('ROW', 'COL')):
        return 'matrix'
    if net.startswith('RGB_'):
        return 'rgb'
    if net.startswith('+') or net == 'GND':
        return 'power'
    return None


def _union(intervals):
    combined = []
    for a, b in sorted(intervals):
        if combined and a <= combined[-1][1]+1e-6:
            combined[-1] = combined[-1][0], max(combined[-1][1], b)
        else:
            combined.append((a, b))
    return combined


class RouteIndex:
    def __init__(self, tracks):
        self.nets = {t['net'] for t in tracks.values() if family(t['net'])}
        self.runs = _runs(tracks, self.nets)
        self.rails = defaultdict(list)
        for r in self.runs:
            a, b = r['start'], r['end']
            for axis in (0, 1):
                if a[1-axis] == b[1-axis] and b[axis]-a[axis] >= RUN:
                    self.rails[r['layer'],axis].append(
                        (a[1-axis], a[axis], b[axis], r['net'], r['width']))
        self.index = UniformNeighbors(self.runs, eligible_nets=self.nets,
                                      min_edge_gap=0, max_edge_gap=MAX_GAP,
                                      preferred_edge_gap_nm=PREFERRED, min_run_nm=RUN)

    def support(self, a, b, layer, net, width, ends=None):
        """Return parallel length, weighted length, continuity and longest run."""
        regions = []
        neighbors = self.index.neighbor_intervals(a, b, layer, net, width)
        if not neighbors:
            return 0., 0., 0., 0.
        _, offset, left, right = frame(a, b)
        for (other, near, other_width), parts in neighbors.items():
            half = (width+other_width)/2
            excess = max(0., abs(offset-near)-half-PREFERRED)
            weight = (half+PREFERRED)/(half+PREFERRED+excess)
            for x, y in _union(parts):
                length = y-x
                if length+1e-6 < RUN:
                    continue
                # A continuous neighbour wins over a succession of short ones.
                regions.append((x, y, weight, weight*length/(length+2*RUN)))
                if ends is not None:
                    # _runs orients each carrier in increasing projection order.
                    if x-left < 1:
                        ends[net, a, layer].add(other)
                    if right-y < 1:
                        ends[net, b, layer].add(other)
        cuts = sorted({v for row in regions for v in row[:2]})
        total = weighted = continuity = 0.
        for x, y in zip(cuts, cuts[1:]):
            active = [r for r in regions if r[0] <= x and r[1] >= y]
            if active:
                total += y-x
                weighted += (y-x)*max(r[2] for r in active)
                continuity += (y-x)*max(r[3] for r in active)
        return total, weighted, continuity, max((b-a for a,b,*_ in regions), default=0.)

    def path_score(self, chain, path):
        length = weighted = continuity = 0.
        for a,b in zip(path, path[1:]):
            _, w, c, _ = self.support(a, b, chain['layer'], chain['net'], chain['width'])
            weighted += w
            continuity += c
            length += dist(a,b)
        return .7*weighted + .3*continuity - 1.25*length - 450_000*(len(path)-2)

    def summary(self, tracks):
        ends = defaultdict(set)
        groups = {name:dict(length=0., parallel=0., weighted=0., continuous=0., longest=0.)
                  for name in ('matrix', 'rgb', 'power')}
        for row in self.runs:
            a, b, net = row['start'], row['end'], row['net']
            values = groups[family(net)]
            parallel, weighted, continuous, longest = self.support(
                a, b, row['layer'], net, row['width'], ends)
            values['length'] += dist(a, b)
            values['parallel'] += parallel
            values['weighted'] += weighted
            values['continuous'] += continuous
            values['longest'] = max(values['longest'], longest)
        turns = bundle_turns(tracks, self.nets, (-10**10,)*2+(10**10,)*2,
                             maximum_gap_nm=MAX_GAP, preferred_gap_nm=PREFERRED)
        vias = {(t['net'], tuple(t['start'])) for t in tracks.values()
                if t['class'] == 'PCB_VIA' and t['net'] in self.nets}
        faces = {r['layer'] for r in self.runs}
        # Only count an actual pair of neighbouring vias, both with support
        # on both faces. Multiple qualifying neighbours never multiply credit.
        joined = set()
        if len(faces) == 2:
            peers = {(n,q):set.intersection(*(ends.get((n,q,f), set()) for f in faces))
                     for n,q in vias}
            paired = [(n,q) for (n,q), adj in peers.items() if adj]
            for n,q in paired:
                if any(m in peers[n,q] and n in peers[m,z] and dist(q,z) <= RUN for m,z in paired):
                    joined.add((n,q))
        merit = sum(.7*g['weighted']+.3*g['continuous']-1.25*g['length']
                    for g in groups.values())
        # Retaining a coordinated turn costs less than an isolated one, but
        # inserting redundant bends or vias cannot increase the objective.
        merit -= 450_000*turns['raw_bends'] - 300_000*turns['shared_bend_equivalents']
        merit -= MM*len(vias) - 250_000*len(joined)
        return dict(groups={k:{m:round(v) for m,v in g.items()} for k,g in groups.items()},
                    shared_turns=turns['bundle_maneuvers'], members=turns['bundled_member_bends'],
                    bends=turns['raw_bends'], via_members=len(joined), vias=len(vias),
                    score=round(merit))


def improves(before, after):
    """Only take wins that keep existing bundle coverage in each family."""
    return (after['score'] > before['score'] and after['vias'] == before['vias']
            and all(after[key] >= before[key] for key in ('shared_turns', 'members', 'via_members'))
            and all(after['groups'][k][metric]+1 >= group[metric]
                    for k,group in before['groups'].items()
                    for metric in ('parallel', 'weighted')))


def candidates(index, chain, clearance):
    """Slide approach diagonals onto rails offset from actual foreign copper."""
    from .bundle_geometry import paths_clear
    from .follow_geometry import simplify
    from .polish_geometry import valid_shape

    old, net, face, width = (chain[k] for k in ('path', 'net', 'layer', 'width'))
    if not valid_shape(old):
        return []
    baseline = index.path_score(chain, old)
    length = sum(map(dist, old, old[1:]))
    if length < 2*RUN:
        return []
    # Keep previously grouped matrix escapes, including their common bends.
    matrix = family(net) == 'matrix'
    if matrix and any(index.support(a,b,face,net,width)[0] for a,b in zip(old,old[1:])):
        return []
    seen = set()
    ranked = []
    for axis in (0,1):
        for i, a in enumerate(old[:-1]):
            for j in range(i+1, min(i+7, len(old))):
                b = old[j]
                u,v = sorted((a[axis], b[axis]))
                if v-u < 2*RUN or abs(a[1-axis]-b[1-axis]) > v-u-RUN:
                    continue
                sign = 1 if a[axis] < b[axis] else -1
                targets = set()
                for y, start, end, other, w in index.rails[face, axis]:
                    if other == net or min(v,end)-max(u,start) < RUN:
                        continue
                    if min(abs(y-p[1-axis]) for p in (a,b)) > 4*MM:
                        continue
                    step = (width+w+1)//2 + max(PREFERRED, clearance+1_000)
                    targets.update((y-step, y+step))
                for y in sorted(targets):
                    near = a[axis]+sign*abs(y-a[1-axis])
                    far = b[axis]-sign*abs(y-b[1-axis])
                    if sign*(far-near) < RUN:
                        continue
                    rail = [(near,y),(far,y)] if not axis else [(y,near),(y,far)]
                    path = tuple(simplify([*old[:i+1], *rail, *old[j:]]))
                    if path in seen or len(path) > len(old)+(0 if matrix else 1):
                        continue
                    seen.add(path)
                    extra = sum(map(dist, path, path[1:]))-length
                    if extra > (1 if matrix else min(600_000, .05*length)):
                        continue
                    if not valid_shape(path) or min(map(dist,path,path[1:])) < width:
                        continue
                    gain = index.path_score(chain, path)-baseline
                    if gain >= 500_000 and paths_clear([path], [width], 0):
                        ranked.append((gain, path))
    return sorted(ranked, key=lambda row: (-row[0], row[1]))
