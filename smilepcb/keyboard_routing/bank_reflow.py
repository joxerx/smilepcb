"""Recover a fragmented lateral MCU bank without moving the field or the other banks."""
from collections import defaultdict
from dataclasses import dataclass
from math import hypot, dist
from pathlib import Path
import re
from statistics import median
import time

from smilepcb.native_worker import p, snapshot
from .bank_geometry import clean_port_path
from .bank_reflow_geometry import (branch_order, corners, covers, envelope, extend, fan,
                                   exit_orders, spread, sweeps, vertical_bridges)
from .finalized_restoration import _refill, _retained_exact
from .generation import generation_profile
from .grid_search import valid_plan
from .grid_search import search as grid_search
from .local_router import LocalRouter, xy, vec


class NoReflowCandidate(ValueError):
    """The optional lateral pass found no candidate before editing copper."""


def uid(t):
    return t.m_Uuid.AsString()


def via(t):
    return t.GetClass() == 'PCB_VIA'


def nodes(t):
    if via(t):
        return [(layer, xy(t.GetPosition())) for layer in (p.F_Cu, p.B_Cu)]
    return [(t.GetLayer(), xy(pt)) for pt in (t.GetStart(), t.GetEnd())]


@dataclass
class Lead:
    net: str
    pad: object
    start: tuple
    chain: list
    end: tuple
    first_turn: float


def walk(pad, face, items, stops, center, sign, radius):
    graph = defaultdict(list)
    for t in items:
        a, b = nodes(t)
        graph[a].append((t, b))
        graph[b].append((t, a))
    start = xy(pad.GetPosition())
    node = (face, start)
    if node not in graph or len(graph[node]) != 1:
        return
    chain = []
    seen = set()
    first = None
    while True:
        other = [(t, z) for t, z in graph[node] if uid(t) not in seen]
        if len(other) != 1:
            break
        t, z = other[0]
        if t.IsLocked():
            break
        if first is None and (via(t) or z[1][1]!=start[1]):
            first = (node[1][0] - start[0]) * sign
        if (z[1][0]-center[0])*sign>radius and not via(t):
            if (node[1][0] - center[0]) * sign > radius * 0.68:
                break
        chain.append(t)
        seen.add(uid(t))
        node = z
        if any((q.IsOnLayer(node[0]) and q.HitTest(vec(node[1])) for q in stops)):
            break
        if abs(node[1][1] - center[1]) > radius * 0.36 or (node[1][0] - center[0]) * sign >= radius:
            break
    # Stubs may meet the rim of a via rather than its centre. At a single
    # crossing of the local envelope, keep the full exterior component.
    def local(q):
        return 0 < (q[0] - center[0]) * sign < radius and abs(q[1] - center[1]) < radius * 0.38
    interior = [t for t in items if all((local(pt) for layer, pt in nodes(t)))]
    frontier=[(t,a,b) for t in items for a,b in (nodes(t),nodes(t)[::-1])
              if local(a[1]) and not local(b[1])]
    if (len(frontier)==1 and not any(local(xy(q.GetPosition())) for q in stops)
            and not any(t.IsLocked() for t in interior+[frontier[0][0]])):
        t, inner, outer = frontier[0]
        if (outer[1][0]-center[0])*sign<radius*1.3:
            chain = interior + [t]
            node = outer
        else:
            chain = interior
            node = inner
    if not chain or (node[1][0] - start[0]) * sign <= 0:
        return
    if any((t.GetClass() not in ('PCB_TRACK', 'PCB_VIA') for t in chain)):
        return
    return Lead(pad.GetNetname(),pad,start,chain,node,
                first if first is not None else sign*(node[1][0]-start[0]))


def banks(board, mcu, column_names, radius):
    center = xy(mcu.GetPosition())
    face = mcu.GetLayer()
    pads = defaultdict(list)
    items = defaultdict(list)
    for f in board.GetFootprints():
        if f == mcu:
            continue
        for pad in f.Pads():
            pads[pad.GetNetname()].append(pad)
    for t in board.GetTracks():
        items[t.GetNetname()].append(t)
    for sign in (-1,1):
        bank = []
        for pad in sorted(mcu.Pads(),key=lambda q:q.GetPosition().y):
            x, y = xy(pad.GetPosition())
            net = pad.GetNetname()
            if (x - center[0]) * sign <= abs(y - center[1]) or net not in column_names:
                continue
            lead = walk(pad, face, items[net], pads[net], center, sign, radius)
            if lead:
                bank.append(lead)
        if len(bank) >= 3 and len({q.net for q in bank}) == len(bank):
            yield (sign, bank)


def world(board, width, deadline, ignored=()):
    return LocalRouter(board,deadline=deadline,compact=True,track_width_nm=width,
                       ignored_copper=set(ignored),
                       deferred_zone_ids={uid(z) for z in board.Zones() if not z.GetIsRuleArea()})


def contacts(router, path, face, net):
    return {i for a,b in zip(path,path[1:]) if a!=b
            for i in router.collisions(p.SHAPE_SEGMENT(vec(a),vec(b),router.track_width),face,net)}


def local_options(board, mcu, bank, sign, reach, deadline, plane):
    layer = mcu.GetLayer()
    center = xy(mcu.GetPosition())
    leads = {q.net for q in bank}
    starts = [q.start for q in bank]
    width = next(t.GetWidth() for q in bank for t in q.chain if not via(t))
    removed = {uid(t) for q in bank for t in q.chain}
    oracle = world(board, width, deadline, removed)
    items = {uid(t): t for t in board.GetTracks()}
    pads = defaultdict(list)
    for fp in board.GetFootprints():
        for q in fp.Pads():
            pads[q.GetNetname()].append(q)
    # A two-pad test signal may pass on the opposite layer. Never touch
    # power, pairs, other matrix pins, or a connector.
    signals={n for n,terms in pads.items() if len(terms)==2 and n not in leads and
             any(q.GetParentFootprint()==mcu for q in terms) and
             any(q.GetParentFootprint().GetReference().startswith('TP') for q in terms)
             and n and not n.startswith(('USB', 'ROW', 'COL', 'RGB', '+', 'VBUS', 'VCC', 'VDD', plane))}
    flexible={u for u,t in items.items() if not t.IsLocked() and
              (t.GetNetname() in signals or t.GetNetname()==plane)}
    step = min((b[1] - a[1] for a, b in zip(starts, starts[1:])))
    gap = max(oracle.minimum_clearance, max((oracle.net_clearances.get(q.net, 0) for q in bank)))
    floor = (gap + width + 24999) // 25000 * 25000
    tick = step // 4
    neck = max((q.pad.GetBoundingBox().GetWidth() // 2 for q in bank)) + gap + width
    neck = (neck + tick - 1) // tick * tick
    span = starts[-1][1] - starts[0][1]
    cx = center[0]
    end = cx + sign * reach
    cache = {}
    def hit(i,a,b):
        key = (i, a, b)
        if key not in cache:
            cache[key] = contacts(oracle, [a, b], layer, bank[i].net)
        return cache[key]
    def check(paths):
        hits = set()
        for i,path in enumerate(paths):
            for a,b in zip(path,path[1:]):
                hits.update(hit(i, a, b))
                if not hits <= flexible:
                    return None
        return hits
    pitches = sorted({step, step * 4 // 5, step * 3 // 4, step * 7 // 10, floor}, reverse=True)
    best = None
    for pitch in pitches:
        if pitch < floor or pitch > step:
            continue
        for offset in range(0,span+1,tick):
            if time.monotonic() >= deadline:
                raise TimeoutError('No time for lateral bank search')
            y0 = starts[0][1] + offset
            if y0 + (len(bank) - 1) * pitch > starts[-1][1]:
                continue
            base = fan(starts, sign, pitch, y0, neck)
            if check(base) is None:
                continue
            near = max((sign * (path[-1][0] - cx) for path in base)) + step * 3
            probe = cx + sign * (near - step)
            if check([path + [(probe, path[-1][1])] for path in base]) is None:
                continue
            for shift in range(-span,span+1,tick):
                if time.monotonic() >= deadline:
                    raise TimeoutError('Lateral corridor deadline')
                if check([[(end-sign*step*4,q[-1][1]+shift),(end,q[-1][1]+shift)]for q in base]) is None:continue
                for cut in range(near,reach-abs(shift)-step*4,step//2):
                    paths = list(extend(base, sign, cx + sign * cut, shift, end))
                    hits = check(paths)
                    if hits is not None:
                        vias = sum((via(items[u]) for u in hits))
                        changes = len({items[u].GetNetname() for u in hits})
                        rank = (changes, vias, -pitch, abs(shift), len(hits), -cut)
                        if best is None or rank < best[0]:
                            best = (rank, paths, hits)
                    if not shift:
                        break
    if best is None:
        raise NoReflowCandidate('No intact lateral corridor')
    return best[1:]


def _return_edges(board,side,plane,hits):
    """Stop at vias and pads; retire only interrupted same-plane links."""
    ground = [t for t in board.GetTracks() if t.GetNetname() == plane]
    pads = [q for f in board.GetFootprints() for q in f.Pads() if q.GetNetname() == plane]
    fixed = {xy(t.GetPosition()) for t in ground if via(t) and uid(t) not in hits}
    shifted = [xy(t.GetPosition()) for t in ground if via(t) and uid(t) in hits]
    graph = defaultdict(list)
    for t in ground:
        if via(t):
            continue
        for key in nodes(t):
            graph[key].append(t)
    take = set()
    todo = [t for t in ground if not via(t) and uid(t) in hits]
    attach = []
    for q in shifted:
        for layer in (p.F_Cu,p.B_Cu):
            for t in graph[layer,q]:
                todo.append(t)
                z = next((v for _, v in nodes(t) if v != q))
                if any(a.IsOnLayer(layer) and a.HitTest(vec(z)) for a in pads):
                    attach.append((q, z, layer, t.GetWidth()))
    if len(attach)!=len(shifted) or len({a[0] for a in attach})!=len(shifted):
        raise ValueError('Return via is not a single-pad launch')
    while todo:
        t = todo.pop()
        if uid(t) in take:
            continue
        take.add(uid(t))
        for layer,pos in nodes(t):
            if pos in fixed or pos in shifted or any(q.IsOnLayer(layer) and q.HitTest(vec(pos)) for q in pads):continue
            if layer != side:
                raise ValueError('Cannot move a branched return on the other layer')
            todo.extend(graph[layer, pos])
    return (take, attach)


def rehome(router,anchor,layer,net,old,step,max_dist):
    """Find a nearby return via with an octilinear lead to the same pad."""
    ring = range(-max_dist, max_dist + 1, step)
    choices = []
    for dx in ring:
        for dy in ring:
            bend = bool(min(abs(dx), abs(dy)) and abs(dx) != abs(dy))
            length = hypot(dx, dy)
            if not length or length > max_dist:
                continue
            q = (anchor[0] + dx, anchor[1] + dy)
            choices.append((length + dist(q, old) * 0.4 + step * 4 * bend, q))
    for _,q in sorted(choices):
        if not router.via_clear(q, net):
            continue
        for path in corners(anchor,q):
            if contacts(router, path, layer, net):
                continue
            # The via can land on the existing feed. Do not stack two tracks.
            if not any(not via(t) and t.GetNetname()==net and t.GetLayer()==layer
                       and all(covers(xy(t.GetStart()),xy(t.GetEnd()),v) for v in path)
                       for t in router.board.GetTracks()):
                router.add_path(path, layer, net)
            router.add_via(q, net)
            return q
    raise ValueError('No local return location ' + str((old, anchor, layer)))


def bridge_testpoint(router,mcu,signal,sign,pitch):
    terms = [q for fp in router.board.GetFootprints() for q in fp.Pads() if q.GetNetname() == signal]
    src = next((q for q in terms if q.GetParentFootprint() == mcu))
    target = next((q for q in terms if q != src))
    a = xy(src.GetPosition())
    b = xy(target.GetPosition())
    for direction in (sign,-sign):
        for d in range(pitch*2,pitch*9,pitch//4):
            q = (a[0] + direction * d, a[1])
            if not router.via_clear(q, signal):
                continue
            if contacts(router, [a, q], mcu.GetLayer(), signal):
                continue
            for path in corners(q,b):
                if target.GetLayer() == mcu.GetLayer() or contacts(router, path, target.GetLayer(), signal):
                    continue
                router.add_path([a, q], mcu.GetLayer(), signal)
                router.add_via(q, signal)
                router.add_path(path, target.GetLayer(), signal)
                return q
    raise ValueError('No testpoint bridge')


def prepare(board,mcu,bank,sign,paths,hits,deadline,plane):
    side = mcu.GetLayer()
    items = {uid(t): t for t in board.GetTracks()}
    plane_edges, attach = _return_edges(board, side, plane, hits)
    signals = {items[h].GetNetname() for h in hits} - {plane}
    removed = plane_edges | hits | {uid(t) for q in bank for t in q.chain}
    removed.update((k for k, t in items.items() if t.GetNetname() in signals))
    if any((items[k].IsLocked() for k in removed)):
        raise ValueError('Locked route')
    width = next(t.GetWidth() for q in bank for t in q.chain if not via(t))
    step = min((b.start[1] - a.start[1] for a, b in zip(bank, bank[1:])))
    for lead in bank:
        lead.chain.clear()  # Native wrappers become invalid on board.Delete.
    for k in sorted(removed):
        board.Delete(items[k])
    router = world(board, width, deadline)
    for lead,path in zip(bank,paths):
        conflicts = contacts(router, path, side, lead.net)
        if conflicts:
            raise ValueError('Bank spacing conflict: ' + lead.net + str(conflicts))
        router.add_path(path, side, lead.net)
    for signal in sorted(signals):
        bridge_testpoint(router, mcu, signal, sign, step)
    moved = []
    for old,anchor,layer,w in sorted(attach):
        router.track_width = w
        pos = rehome(router, anchor, layer, plane, old, step // 4, step * 6)
        moved.append((old, pos))
    router.track_width = width
    return (router, removed, moved)


def _short_crossings(router, face, lead, start, sign, step):
    """Offer short bridges along the same octile path, with an earlier entry if needed."""
    layer, z = lead.end
    other = p.B_Cu if face == p.F_Cu else p.F_Cu
    dx = sign * (z[0] - start[0])
    dy = z[1] - start[1]
    if dx <= 0:
        return

    def entrance(distance):
        q = (start[0] + sign * distance, start[1])
        if (router.via_clear(q, lead.net)
                and not contacts(router, [start, q], face, lead.net)):
            return q
        return None

    if dx > abs(dy) > 0:
        for d in range(dx - abs(dy), -1, -step):
            if router.expired():
                raise TimeoutError("Crossover deadline")
            turn = (start[0] + sign * d, start[1])
            v = next((q for k in range(d, -1, -step) if (q := entrance(k))), None)
            if v is None:
                continue
            head = [start] if v == start else [start, v]
            hop = [v] if v == turn else [v, turn]
            end = (turn[0] + sign * abs(dy), z[1])
            if layer != face:
                tail = hop + ([end, z] if end != z else [z])
                yield [(face, head), (other, tail)], [v]
                continue
            for length in range(min(abs(dy), 2*step), abs(dy)+1, step):
                q = (turn[0] + sign * length, turn[1] + (length if dy > 0 else -length))
                if not router.via_clear(q, lead.net):
                    continue
                tail = [q] + ([end] if q != end and end != z else []) + ([z] if q != z else [])
                yield [(face, head), (other, hop + [q]), (face, tail)], [v, q]

    if layer == face and not router.via_clear(z, lead.net):
        return
    for d in range(0, dx, step):
        q = entrance(d)
        if q is None:
            continue
        for path in corners(q, z):
            legs = [(face, [start, q] if d else [start]), (other, path)]
            if layer == face:
                yield legs + [(face, [z])], [q, z]
            else:
                yield legs, [q]


def _crossings(router, face, lead, start, sign, step):
    yield from _short_crossings(router, face, lead, start, sign, step)
    layer, z = lead.end
    other = p.B_Cu if face == p.F_Cu else p.F_Cu
    if layer == face:
        for q, v, bend in vertical_bridges(start, z, sign, step):
            if router.expired():
                raise TimeoutError("Vertical crossover deadline")
            if not router.via_clear(q, lead.net) or not router.via_clear(v, lead.net):
                continue
            head = [start, q] if q != start else [start]
            tail = [v, bend, z] if v != bend else [v, z]
            yield [(face, head), (other, [q, v]), (face, tail)], [q, v]


def reconnect(router, side, bank, paths, sign, step):
    # All departures must fit before the first tail is attached.
    gap = max(router.minimum_clearance, *(router.net_clearances.get(q.net, 0) for q in bank))
    pitch = max(step, (router.via_width + router.track_width)//2 + gap + step//8)
    releases = list(spread(paths, sign, pitch))
    for lead, path in zip(bank, releases):
        if contacts(router, path, side, lead.net):
            raise ValueError("Splay conflict")
        router.add_path(path, side, lead.net)

    splay_added = len(router.added)
    order = branch_order([r[-1] for r in releases], [q.end for q in bank], side)

    def connect(i, current, allow_grid=False):
        lead = bank[i]
        layer, z = lead.end
        # Reconnect at the actual end. Moving the takeoff onto the
        # interior of an existing segment would leave a dangling stub.
        start = releases[i][-1]
        if layer == side:
            approach = [paths[i][-2]] + releases[i]
            direct = next((path for path in sweeps(start, z, step)
                           if clean_port_path(approach + path[1:])
                           and not contacts(current, path, side, lead.net)), None)
            if direct:
                current.add_path(direct, side, lead.net)
                return
        for legs, vias in _crossings(current, side, lead, start, sign, step):
            if not valid_plan(current, legs, vias, lead.net):
                continue
            for f, points in legs:
                current.add_path(points, f, lead.net)
            for v in vias:
                current.add_via(v, lead.net)
            return
        if allow_grid:
            # Search only a branch for which all simple shapes failed.
            # The router retains the shared deadline and live obstacles.
            budget = getattr(current, "search_budget_s", None)
            current.search_budget_s = min(2.0, budget) if budget else 2.0
            if grid_search(current, start, z, [side], [layer], lead.net):
                return
        raise ValueError("No simple exit for " + lead.net)

    try:
        for i in order:
            if router.expired():
                raise TimeoutError("Branch deadline")
            connect(i, router)
    except ValueError as first_error:
        # The long shared bundle and its splay are already committed. Roll
        # back only branch copper, rebuild the index, then retry the group.
        branch_ids = set(router.added[splay_added:])
        board = router.board
        for item in list(board.GetTracks()):
            if uid(item) in branch_ids:
                board.Delete(item)
        clean_router = world(board, router.track_width, router.deadline)
        succeeded = False
        for candidate_order in exit_orders(order):
            if clean_router.expired():
                raise TimeoutError("Grouped branch deadline")
            trial = clean_router
            try:
                for i in candidate_order:
                    if trial.expired():
                        raise TimeoutError("Grouped branch deadline")
                    connect(i, trial, allow_grid=True)
            except ValueError:
                added = set(trial.added)
                for item in list(board.GetTracks()):
                    if uid(item) in added:
                        board.Delete(item)
                clean_router = world(board, router.track_width, router.deadline)
                continue
            order = candidate_order
            succeeded = True
            break
        if not succeeded:
            raise first_error
    return [bank[i].net for i in order]


def _pick(board, chip, columns):
    switches = [xy(f.GetPosition()) for f in board.GetFootprints()
                if re.fullmatch(r"SW[0-9]+", f.GetReference())]
    ys = sorted({q.GetPosition().y for q in chip.Pads()
                 if abs(q.GetPosition().x-chip.GetPosition().x) > abs(q.GetPosition().y-chip.GetPosition().y)})
    if len(ys) < 3:
        raise ValueError("No lateral pin pitch")
    step = min(b-a for a, b in zip(ys, ys[1:]))
    unit = envelope(switches, step)
    eligible = []
    for sign, bank in banks(board, chip, columns, 2 * unit):
        if any(b.start[1]-a.start[1] != step for a, b in zip(bank, bank[1:])):
            continue
        if any(not q.chain for q in bank):
            continue
        if len({t.GetWidth() for q in bank for t in q.chain if not via(t)}) != 1:
            continue
        # A coherent turn, even one close to the pads, is not fragmentation.
        fragmented = sum(any(via(t) and abs(xy(t.GetPosition())[0] - q.start[0]) < unit // 2
                             for t in q.chain) or q.first_turn < 0 for q in bank)
        if fragmented and median(q.first_turn for q in bank) < 3*step:
            eligible.append((fragmented, sign, bank))
    if not eligible:
        raise NoReflowCandidate("No fragmented shared bank to improve")
    _, sign, bank = max(eligible, key=lambda x: x[0])
    reach = min(unit + len(bank)*step,
                min(sign*(q.end[1][0]-chip.GetPosition().x) for q in bank) - 2*step)
    return sign, bank, step, reach


def reflow_copy(source, destination, *, timeout_s=45, controller="U_MCU", plane="GND"):
    """Build a candidate in isolation. Caller must qualify the copy using KiCad DRC."""
    source = Path(source).resolve(strict=True)
    destination = Path(destination).resolve()
    if destination.exists() or destination.suffix != ".kicad_pcb":
        raise ValueError("Expected a new .kicad_pcb destination")
    deadline = time.monotonic() + timeout_s
    board = p.LoadBoard(str(source))
    if board.GetCopperLayerCount() != 2:
        raise ValueError("Bank recovery expects two copper layers")
    before = snapshot(board)
    chip = board.FindFootprintByReference(controller)
    if not chip:
        raise ValueError("Missing controller")
    columns = {q.GetNetname() for q in chip.Pads() if re.fullmatch(r"COL[0-9]+", q.GetNetname())}
    sign, bank, step, reach = _pick(board, chip, columns)
    with generation_profile("dsn-process-v2"):
        paths, hits = local_options(board, chip, bank, sign, reach, deadline, plane)
        router, removed, moved = prepare(board, chip, bank, sign, paths, hits, deadline, plane)
        order = reconnect(router, chip.GetLayer(), bank, paths, sign, step)
    _refill(board, deadline)
    after = _retained_exact(board, before, removed)
    # A missing track, a changed UUID or extra stub on the opposite bank
    # invalidates the entire proposal even if connectivity still passes.
    protected = {pad.GetNetname() for pad in chip.Pads()
                 if (pad.GetPosition().x-chip.GetPosition().x)*sign < 0
                 and pad.GetNetname().startswith(("ROW", "COL"))}

    def protected_tracks(state):
        return {key: t for key, t in state["tracks"].items() if t["net"] in protected}

    if protected_tracks(before) != protected_tracks(after):
        raise ValueError("Reflow touched the opposite matrix bank")
    if board.GetConnectivity().GetUnconnectedCount(False):
        raise ValueError("Reflow opened connections after zone refill")
    if time.monotonic() >= deadline:
        raise TimeoutError("Copy verification deadline")
    if not p.SaveBoard(str(destination), board):
        raise ValueError("Could not save board copy")
    return dict(order=order, side=sign, reach_nm=reach, pitch_nm=paths[1][-1][1]-paths[0][-1][1],
                removed=len(removed), retained=len(before["tracks"])-len(removed),
                moved_returns=len(moved), affected=sorted({before["tracks"][u]["net"] for u in removed}))


if __name__ == "__main__":
    import argparse
    import json
    parser = argparse.ArgumentParser(description=reflow_copy.__doc__)
    parser.add_argument("source")
    parser.add_argument("destination")
    options = parser.parse_args()
    print(json.dumps(reflow_copy(options.source, options.destination)))
