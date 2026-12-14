"""Trade repeated lane bridges for one local, checked obstruction detour."""
from collections import Counter, defaultdict
from dataclasses import dataclass
import math
import time

from .corridor_geometry import offset_path
from .follow_geometry import simplify


@dataclass(frozen=True)
class Lane:
    net: str
    axis: int
    width: int
    far: tuple
    near: tuple
    far_via: tuple
    ids: frozenset


def _other(track, point):
    a, z = tuple(track['start']), tuple(track['end'])
    return z if a == point else a


def bridge_groups(tracks, *, nets, face, protected, bounds):
    """Find neighbouring, equal-offset bridges with one arm on each side."""
    via = defaultdict(list)
    arms = defaultdict(list)
    for uid, track in tracks.items():
        if track['net'] not in nets:
            continue
        key = track['net'], tuple(track['start'])
        if track['class'] == 'PCB_VIA' and {track['top'], track['bottom']} == {0, 2}:
            via[key].append(uid)
        elif track['class'] == 'PCB_TRACK':
            for point in (track['start'], track['end']):
                arms[track['net'], tuple(point)].append((uid, track))
    buckets = defaultdict(list)
    for uid, bridge in tracks.items():
        net = bridge['net']
        if net not in nets or bridge['class'] != 'PCB_TRACK' or bridge['layer'] == face:
            continue
        width = bridge['width']
        ends = tuple(tuple(bridge[key]) for key in ('start', 'end'))
        if math.dist(*ends) > 4_000_000 or not all(
                bounds[0] <= x <= bounds[2] and bounds[1] <= y <= bounds[3] for x,y in ends):
            continue
        vias = [via[net, point] for point in ends]
        continuations = [[(arm_id, t) for arm_id,t in arms[net,point] if arm_id != uid] for point in ends]
        if any(len(v) != 1 for v in vias) or any(len(a) != 1 for a in continuations):
            continue
        ids = frozenset([uid, *(v[0] for v in vias), *(a[0][0] for a in continuations)])
        if ids & protected or any(tracks[i]['locked'] for i in ids):
            continue
        if any(a[0][1]['layer'] != face or a[0][1]['width'] != width for a in continuations):
            continue
        outside = [_other(a[0][1], point) for point,a in zip(ends,continuations)]
        for axis in (0, 1):
            tangent = 1-axis
            left, right = sorted((0, 1), key=lambda i: ends[i][axis])
            f, n = ends[left], ends[right]
            far, near = outside[left], outside[right]
            if (far[tangent] != f[tangent] or near[tangent] != n[tangent] or
                    not far[axis] < f[axis] < n[axis] < near[axis] or
                    max(f[axis]-far[axis], near[axis]-n[axis]) < 4_000_000):
                continue
            buckets[axis,width,n[tangent]-f[tangent]].append(Lane(net,axis,width,far,near,f,ids))
    groups = []
    for (axis,_,_), lanes in buckets.items():
        tangent = 1-axis
        lanes.sort(key=lambda lane: (lane.far[tangent],lane.far_via[axis],lane.net))
        run = []
        for lane in lanes:
            if run and (lane.far[tangent]-run[-1].far[tangent] > 750_000 or
                        abs(lane.far_via[axis]-run[-1].far_via[axis]) > 2_000_000 or
                        lane.net in {q.net for q in run}):
                run = []
            run.append(lane)
            for size in range(2,min(6,len(run))+1):
                groups.append(tuple(run[-size:]))
    return sorted(groups,key=lambda group: (-len(group),tuple((q.far_via,q.net) for q in group)))


def shared_paths(group, bend):
    """Use the original lane pitch and derive a common offset turn."""
    axis = group[0].axis
    tangent = 1-axis
    start = max(q.far[axis] for q in group)
    end = min(q.near[axis] for q in group)
    first = group[0]
    old, new = first.far[tangent], first.near[tangent]
    swing = abs(new-old)
    if not start < bend or not bend+swing < end:
        return None
    spine = [(start,old),(bend,old),(bend+swing,new),(end,new)] if swing else [(start,old),(end,new)]
    paths = []
    for lane in group:
        offset = lane.far[tangent]-old
        try:
            path = offset_path(spine,offset) if offset else spine
        except ValueError:
            return None
        path = [(v,u) for u,v in path] if axis else path
        if path[1][axis] <= lane.far[axis] or path[-2][axis] >= lane.near[axis]:
            return None
        paths.append([lane.far,*path[1:-1],lane.near])
    return paths


def _blocker_spans(chains, tracks, collisions):
    for chain in chains:
        ids = chain['ids']
        if not collisions <= set(ids):
            continue
        points = [chain['path'][0]]
        for uid in ids:
            points.append(_other(tracks[uid],points[-1]))
        hits = [i for i,uid in enumerate(ids) if uid in collisions]
        tried = set()
        for padding in (2,3,1,0,4):
            i, j = max(0,min(hits)-padding), min(len(ids),max(hits)+1+padding)
            if (i,j) not in tried and math.dist(points[i],points[j]) <= 26_000_000:
                tried.add((i,j))
                yield chain, set(ids[i:j]), points[i], points[j]


def reroute_blockers(board, *, bundle_nets, movable_ids, protected_ids, face, deadline):
    from smilepcb.native_worker import p, snapshot
    from .bundle_polish import extract_chains
    from .grid_search import search
    from .local_router import LocalRouter, vec
    from .obstacle_bundles import _physical_connection, commit_obstacle_group
    from .virtual_copper import VirtualCopper

    report = dict(accepted=False, trials=0, rewrites=[], searches=[])
    stop = deadline - 4
    if stop-time.monotonic() < 3:
        return report
    chip = next(f for f in board.GetFootprints() if f.GetReference()=='U_MCU')
    center = chip.GetPosition()
    radius = 24_000_000
    bounds = (center.x-radius,center.y-radius,center.x+radius,center.y+radius)
    zones = tuple(z.m_Uuid.AsString() for z in board.Zones() if not z.GetIsRuleArea())
    before = snapshot(board)
    tracks = before['tracks']
    protected = set(protected_ids) | {u for u,t in tracks.items() if t['locked']}
    movable = set(movable_ids) & tracks.keys() - protected
    groups = bridge_groups(tracks,nets=bundle_nets,face=face,protected=protected,bounds=bounds)
    report['groups'] = [list(q.net for q in group) for group in groups[:16]]
    for group in groups[:16]:
        if time.monotonic() >= stop:
            break
        scope = set().union(*(lane.ids for lane in group))
        width, axis = group[0].width, group[0].axis
        oracle = LocalRouter(board,compact=True,track_width_nm=width,ignored_copper=scope,
                             deadline=stop,deferred_zone_ids=zones)
        old_crossing = min(q.far_via[axis] for q in group)
        chain_cache = {}
        for shift in (3_500_000, 3_000_000, 2_000_000, 1_000_000, 0, -1_000_000):
            if time.monotonic() >= stop:
                break
            paths = shared_paths(group,old_crossing-shift)
            if not paths:
                continue
            collisions = {u for lane,path in zip(group,paths) for a,z in zip(path,path[1:])
                          for u in oracle.collisions(p.SHAPE_SEGMENT(vec(a),vec(z),width),face,lane.net)}
            if not collisions or not collisions <= movable:
                continue
            blocker_nets = {tracks[u]['net'] for u in collisions}
            if len(blocker_nets) != 1 or blocker_nets & {q.net for q in group}:
                continue
            blocker = next(iter(blocker_nets))
            if blocker not in chain_cache:
                try:
                    chain_cache[blocker] = extract_chains(board,eligible_nets={blocker},
                        protected_ids=tracks.keys()-movable,deadline=stop,deferred_zone_ids=zones,
                        max_points=64,min_length_nm=0)
                except TimeoutError:
                    return report
            for chain, cut, a, z in _blocker_spans(chain_cache[blocker],tracks,collisions):
                if stop-time.monotonic() < 1:
                    return report
                report['trials'] += 1
                world = VirtualCopper(board,compact=True,track_width_nm=width,ignored_copper=scope|cut,
                    deadline=min(stop,time.monotonic()+5),deferred_zone_ids=zones)
                for lane,path in zip(group,paths):
                    if not all(world.clear(p.SHAPE_SEGMENT(vec(u),vec(v),width),face,lane.net)
                               for u,v in zip(path,path[1:])):
                        break
                    world.add_path(path,face,lane.net)
                else:
                    world.track_width = chain['width']
                    world.grid_step = 250_000
                    world.heuristic_weight = 3
                    world.via_cost_nm = 4_000_000
                    world.routing_penalty = lambda shape,layer,net,via: (0 if via or layer==chain['layer'] else 2*shape.GetTotalLength())
                    layer = chain['layer']
                    targets = [z]
                    # Offer a straight finish on the existing terminal's rail.
                    # It can guide the row along free space below the bundle.
                    travel = z[axis]-a[axis]
                    if abs(travel) >= 4_000_000 and a[1-axis] != z[1-axis]:
                        rail = list(z)
                        rail[axis] = a[axis] + (2_000_000 if travel > 0 else -2_000_000)
                        rail = tuple(rail)
                        if world.clear(p.SHAPE_SEGMENT(vec(rail),vec(z),chain['width']),layer,blocker):
                            targets.insert(0,rail)
                    found = False
                    for target in targets:
                        world.search_budget_s = 2
                        world.connection_failures = Counter()
                        def admit(legs,vias,net):
                            if target != z:
                                last_face,last_path = legs[-1]
                                legs = [*legs[:-1], (last_face,simplify([*last_path,z]))]
                            return (len(vias) < 2*len(group) and _physical_connection(
                                world,dict(legs=legs,vias=vias),a,z,net,bounds,emit=False))
                        world.grid_plan_admission = admit
                        found = search(world,a,target,[layer],[layer],blocker)
                        report['searches'].append(dict(net=blocker,endpoints=[a,z],target=target,bend=old_crossing-shift,
                            native=getattr(world,'last_search',{}),rejections=dict(world.connection_failures)))
                        if found:
                            if target != z:
                                world.add_path([target,z],layer,blocker)
                            break
                    if not found:
                        continue
                    plan = dict(removed_ids=scope|cut,operations=world.operations,source_snapshot=before,
                                deferred_zone_ids=zones)
                    outcome = commit_obstacle_group(board,plan,protected_ids=protected,deadline=deadline)
                    if outcome['accepted']:
                        return dict(report,accepted=True,**{k:v for k,v in outcome.items() if k!='accepted'},
                            rewrites=[dict(nets=[q.net for q in group],blocker=blocker,face=face,
                                paths=paths,blocker_endpoints=[a,z],retired_vias=2*len(group),
                                added_vias=sum(op['kind']=='via' for op in world.operations))])
                    report['last_rejection'] = outcome['reason']
    return report
