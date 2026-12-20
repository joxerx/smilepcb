"""Refine only generated, unlocked chains on a disposable board copy."""
from collections import defaultdict
import time

from smilepcb.native_worker import p, snapshot
from .bundle_polish import retained_contacts_clear, _joins_clear
from .corner_cleanup import alternatives, corners, retained_ends, stair_shortcuts
from .local_router import LocalRouter, vec, xy
from .polish_geometry import chains, shape_score
from .role_quality import _runs
from .visual_geometry import UniformNeighbors
from .via_junction_polish import _pad_contacts_clear


def _work(board, state, field, owned, protected, *, access_only=False, whole=False):
    # Centre contacts split paths even if two independent routes end on one pad.
    fixed = set()
    pads = defaultdict(dict)
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            for face in (p.F_Cu, p.B_Cu):
                if pad.IsOnLayer(face):
                    fixed.add((pad.GetNetname(), face, xy(pad.GetPosition())))
                    box = pad.GetBoundingBox()
                    size = (box.GetWidth(), box.GetHeight())
                    pads[pad.GetNetname(), face][xy(pad.GetPosition())] = size
    groups = defaultdict(dict)
    for uid, t in state['tracks'].items():
        role = field['roles'].get(uid)
        if (uid in owned and uid not in protected and not t['locked']
                and t['class'] == 'PCB_TRACK' and t['net'] not in ('USB_DP', 'USB_DM')
                and (role in ('column_access', 'row_access') or role is None and not access_only)
                and uid not in field['prerequisite_tracks']):
            groups[role][uid] = t
            continue
        faces = (p.F_Cu, p.B_Cu) if t['class'] == 'PCB_VIA' else (t['layer'],)
        for face in faces:
            for q in (t['start'], t['end']):
                fixed.add((t['net'], face, tuple(q)))
    for role, rows in groups.items():
        # A long run passing through a pad may have a T contact away from
        # its centre. Anchor that joint rather than moving the through run.
        for t in rows.values():
            net, face = t['net'], t['layer']
            a, b = tuple(t['start']), tuple(t['end'])
            if max(abs(a[0]-b[0]), abs(a[1]-b[1])) < 2000000:
                continue
            for q in (a, b):
                for (x, y), (w, h) in pads[net, face].items():
                    if abs(q[0]-x)*2 < w and abs(q[1]-y)*2 < h:
                        fixed.add((net, face, q))
                        break
        for chain in chains(rows, fixed):
            ends = pads[chain['net'], chain['layer']]
            path = chain['path']
            if 3 <= len(path) <= 32 and (whole or access_only or corners(path, chain['width']) or
                                         path[0] in ends or path[-1] in ends or
                                         any(stair_shortcuts(path, chain['width']))):
                yield role, chain, ends


def _install(board, path, chain):
    for a, b in zip(path, path[1:]):
        t = p.PCB_TRACK(board)
        t.SetStart(vec(a))
        t.SetEnd(vec(b))
        t.SetNet(board.FindNet(chain['net']))
        t.SetWidth(chain['width'])
        t.SetLayer(chain['layer'])
        board.Add(t)
        yield t


def _clear(board, router, items, path, chain, skip, *, caps=(), same_net=None):
    face, width, net = chain['layer'], chain['width'], chain['net']
    if not all(router.clear(p.SHAPE_SEGMENT(vec(a), vec(b), width), face, net)
               for a, b in zip(path, path[1:])):
        return False
    return (_joins_clear(board, path, face, net, skip, same_net)
            and _pad_contacts_clear(board, path, face, net, width, router)
            and retained_contacts_clear(board, path, face, net, width, ignored_ids=skip,
                                        oracle=router, track_items=items, terminal_caps=caps,
                                        retained_ends=tuple(retained_ends(chain['path'], path))))


def _align(board, field, owned, protected, removed, roles, deadline, deferred, *, aligned, pairs=False):
    """Recheck the whole group with only its own old lanes lifted."""
    from .shared_turns import groups, proposals
    current = dict(field, roles={**field['roles'], **roles})
    work = _work(board, snapshot(board), current, owned | roles.keys(), protected, access_only=True)
    chains = [dict(chain, role=role) for role, chain, _ in work]
    changed = []
    taken = set()
    for group in sorted(groups(chains, pairs=pairs), key=len, reverse=True):
        keys = {s.bend_key(chains) for s in group}
        if aligned & keys or any(s.index in taken for s in group):
            continue
        if not any(proposals(group, chains, 0)):
            continue
        bundle = [chains[s.index] for s in group]
        old_ids = {uid for chain in bundle for uid in chain['ids']}
        router = LocalRouter(board, deadline=deadline, compact=True, ignored_copper=old_ids,
                             deferred_zone_ids=deferred)
        nets = [c['net'] for c in bundle]
        gap = max(router.minimum_clearance, *(router.net_clearances.get(n, 0) for n in nets))
        items = {t.m_Uuid.AsString(): t for t in board.GetTracks()}
        for paths in proposals(group, chains, gap):
            if time.monotonic() >= deadline:
                raise TimeoutError('Shared turn search expired')
            if not all(_clear(board, router, items, path, chain, old_ids)
                       for path, chain in zip(paths, bundle)):
                continue
            for uid in old_ids:
                board.Delete(items[uid])
                if uid in roles:
                    del roles[uid]  # An intermediate rewrite, absent from the source.
                else:
                    removed.add(uid)
            for chain, path in zip(bundle, paths):
                for t in _install(board, path, chain):
                    roles[t.m_Uuid.AsString()] = chain['role']
            aligned.update(keys)
            taken.update(s.index for s in group)
            changed.append(dict(nets=nets, layer=board.GetLayerName(bundle[0]['layer']),
                                pitch_nm=group[1].y-group[0].y, after=paths,
                                before=[c['path'] for c in bundle]))
            break
    return changed


def _prune(board, original, field, owned, protected, removed, roles):
    from .contact_pruning import prune_contacts
    items = {t.m_Uuid.AsString(): t for t in board.GetTracks()}
    traces, anchors = {}, defaultdict(list)
    movable = set()
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            box = pad.GetBoundingBox()
            for face in (p.F_Cu, p.B_Cu):
                if pad.IsOnLayer(face):
                    anchors[pad.GetNetname(),face].append(
                        (box.GetLeft(),box.GetTop(),box.GetRight(),box.GetBottom()))
    current = snapshot(board)['tracks']
    blocked = set()
    for uid,t in current.items():
        net, face = t['net'], t['layer']
        if t['class'] == 'PCB_VIA':
            x,y = t['start']
            r = (t['width']+1)//2
            for side in (p.F_Cu, p.B_Cu):
                anchors[net,side].append((x-r,y-r,x+r,y+r))
        elif t['class'] != 'PCB_TRACK':
            blocked.add((net,face))
        else:
            traces[uid] = t
            if ((uid in owned or uid not in original) and not t['locked']
                    and uid not in protected and uid not in field['prerequisite_tracks']
                    and net not in ('USB_DP','USB_DM')
                    and field['roles'].get(uid) in (None, 'column_access', 'row_access')):
                movable.add(uid)
    movable = {u for u in movable if (traces[u]['net'], traces[u]['layer']) not in blocked}
    changes = prune_contacts(traces, movable, anchors)
    history = []
    for uid, parts in changes.items():
        t = traces[uid]
        role = roles.pop(uid, field['roles'].get(uid))
        if uid in original:
            removed.add(uid)
        board.Delete(items[uid])
        for a,b in parts:
            for new in _install(board, [a,b], t):
                if role is not None:
                    roles[new.m_Uuid.AsString()] = role
        history.append(dict(net=t['net'], layer=board.GetLayerName(t['layer']),
                            before=[t['start'], t['end']], after=parts))
    return history


def _continue_feeders(board, field, owned, protected, removed, roles, deadline, deferred):
    """Select one joint extension. Do not edit the board during search."""
    from functools import lru_cache
    from .feeder_continuation import windows, plan, shared_corners
    from .bundle_geometry import paths_clear
    from .polish_geometry import valid_shape

    current = dict(field, roles={**field['roles'], **roles})
    work = _work(board, snapshot(board), current, owned | roles.keys(), protected, access_only=True)
    chains = [dict(chain, role=role) for role, chain, _ in work if valid_shape(chain['path'])]
    trials = windows(chains)
    if not trials or time.monotonic() >= deadline:
        return []
    locks = shared_corners(chains)
    router = LocalRouter(board, deadline=deadline, compact=True, deferred_zone_ids=deferred)
    items = {t.m_Uuid.AsString(): t for t in board.GetTracks()}
    via_points = {(t.GetNetname(), xy(t.GetPosition())) for t in items.values() if t.GetClass() == 'PCB_VIA'}

    @lru_cache(maxsize=16384)
    def collisions(i, a, b):
        c = chains[i]
        shape = p.SHAPE_SEGMENT(vec(a), vec(b), c['width'])
        return frozenset(router.collisions(shape, c['layer'], c['net']))

    # A proposal on an unfinished plane is advisory. Recheck the winning
    # paths against a fresh native index and then refill the whole board.
    proposals = []
    search_until = deadline - 2
    for trial in trials:
        kind, _, _, group, pitch, old = trial
        if time.monotonic() >= search_until:
            break
        if kind and not all((chains[t.index]['net'], chains[t.index]['path'][-1 if t.reverse else 0])
                            in via_points for t in group):
            continue
        bundle = [chains[t.index] for t in group]
        skip = {u for c in bundle for u in c['ids']}
        gap = max(router.minimum_clearance, *(router.net_clearances.get(c['net'], 0) for c in bundle))
        def clear(i, path):
            return all(collisions(i, a, b) <= skip for a, b in zip(path, path[1:]))
        result = plan(trial, locks, gap, clear, search_until)
        if not result:
            continue
        score, paths = result
        proposals.append((score, paths, bundle, skip, gap, old, pitch, kind))

    for score, paths, bundle, skip, gap, old, pitch, kind in sorted(proposals, key=lambda q:q[0], reverse=True):
        if time.monotonic() >= deadline:
            break
        if not paths_clear(paths, [c['width'] for c in bundle], gap):
            continue
        check = LocalRouter(board, deadline=deadline, compact=True, ignored_copper=skip, deferred_zone_ids=deferred)
        if not all(_clear(board, check, items, path, c, skip) for path, c in zip(paths, bundle)):
            continue
        if time.monotonic() >= deadline:
            break
        for c, path in zip(bundle, paths):
            if list(path) == c['path']:
                continue
            for uid in c['ids']:
                board.Delete(items[uid])
                if uid in roles:
                    del roles[uid]
                else:
                    removed.add(uid)
            for track in _install(board, path, c):
                roles[track.m_Uuid.AsString()] = c['role']
        return [dict(nets=[c['net'] for c in bundle], layer=board.GetLayerName(bundle[0]['layer']),
                     mode='via' if kind else 'straight', pitch_nm=pitch, common_nm=score[1],
                     length_change_nm=-round(score[2]), before=[c['path'] for c in bundle], after=paths)]
    return []


def _slide_diagonals(board, tracks, rails, field, eligible, protected, deadline, deferred,
                     removed, original, before):
    """Replace a generated through via and both its arms on the trial board."""
    from . import via_junction_polish as junction
    from .diagonal_junction import proposals
    from .role_quality import projected_tracks
    from .route_cohesion import RouteIndex, family

    nets = {n for (n,_,_,_), spans in rails.items()
            if family(n) in ('rgb', 'power') and any(c is not None for _,_,c in spans)}
    if not nets or time.monotonic() >= deadline:
        return [], before
    blocked = ((tracks.keys() - eligible) | protected | field['prerequisite_tracks'].keys()
               | field['roles'].keys()) & tracks.keys()
    try:
        stars = junction.via_stars(board, eligible_nets=nets, protected_ids=blocked,
                                   deadline=deadline, deferred_zone_ids=deferred)
    except TimeoutError:
        return [], before

    moves = []
    items = {t.m_Uuid.AsString(): t for t in board.GetTracks()}
    used = set()
    for star in stars:
        if time.monotonic() >= deadline-1:
            break
        ids = set(star['track_rows'])
        if ids & used:
            continue
        options = sorted(proposals(star, rails))
        if not options:
            continue
        oracle = junction._oracle(board, star, deadline, deferred)
        if not junction._old_contacts_clear(board, star, oracle):
            continue
        uid, net = star['via_id'], star['net']
        for *_, site, paths in options:
            if time.monotonic() >= deadline-1:
                return moves, before
            if not junction._admissible(board, star, site, paths, oracle):
                continue
            legs = [(arm['layer'], net, arm['width'], path)
                    for arm,path in zip(star['arms'], paths)]
            trial = projected_tracks(tracks, ids, legs)
            trial[uid] = dict(tracks[uid], start=site, end=site)
            after = RouteIndex(trial).summary(trial)
            # Equal gaps may have a lower pairwise weight than one tight pair.
            # Preserve measured support, coordinated turns and the overall merit.
            if (after['score'] <= before['score'] or after['bends'] >= before['bends']
                    or any(after[k] < before[k] for k in ('shared_turns','members','via_members'))
                    or any(after['groups'][k]['parallel']+1 < row['parallel']
                           for k,row in before['groups'].items())):
                continue
            if time.monotonic() >= deadline:
                return moves, before
            # Keep source identities immutable. The outer finish transaction
            # checks fresh ownership, connectivity, planes and saved geometry.
            via = items[uid].Duplicate()
            via.SetUuid(p.KIID())
            via.SetPosition(vec(site))
            for u in ids:
                board.Delete(items[u])
            board.Add(via)
            for arm,path in zip(star['arms'],paths):
                list(_install(board,path,arm))
            removed.update(ids & original.keys())
            used.update(ids)
            moves.append(dict(net=net, old_via=star['origin'], new_via=site,
                              layers=[board.GetLayerName(a['layer']) for a in star['arms']],
                              before=[a['path'] for a in star['arms']], after=paths))
            tracks = snapshot(board)['tracks']
            before = after
            break
    return moves, before


def _whole_routes(board, field, owned, protected, removed, roles, deadline, deferred, original,
                  previous=None):
    """Propose disjoint edits, then score the entire projected board before emission."""
    from .bundle_polish import _box
    from .role_quality import projected_tracks
    from .diagonal_junction import guides, shared_segments
    from .route_cohesion import RouteIndex, candidates, family, improves, MM

    state = snapshot(board)
    tracks = state['tracks']
    current = dict(field, roles={**field['roles'], **roles})
    eligible = owned | (tracks.keys()-original.keys())
    index = RouteIndex(tracks)
    rails = guides(index)
    before = previous if previous is not None else index.summary(tracks)
    report = dict(before=before, after=before, changes=[], junctions=[], proposed=0)
    if previous is None and rails:
        moves, before = _slide_diagonals(board, tracks, rails, current, eligible, protected,
                                         deadline-8, deferred, removed, original, before)
        if moves:
            report.update(junctions=moves, after=before)
            state = snapshot(board)
            tracks = state['tracks']
            eligible = owned | (tracks.keys()-original.keys())
            index = RouteIndex(tracks)
            rails = guides(index)
    router = LocalRouter(board, deadline=deadline, compact=True, deferred_zone_ids=deferred)
    options = []
    for role, chain, _ in _work(board, state, current, eligible, protected, whole=True):
        if time.monotonic() >= deadline-3:
            return report
        net = chain['net']
        if not family(net) or (family(net) == 'matrix' and not role):
            continue
        clearance = max(router.minimum_clearance, router.net_clearances.get(net, 0))
        # A long pair elsewhere must not displace a three-lane diagonal.
        if any(shared_segments(rails,chain)):
            continue
        choices = candidates(index, chain, clearance)
        if choices:
            options.append((choices, chain, role))

    report['proposed'] = len(options)
    items = {t.m_Uuid.AsString(): t for t in board.GetTracks()}
    by_net = defaultdict(list)
    for t in items.values():
        by_net[t.GetNetname()].append(t)
    selected, regions = [], []
    for choices, chain, role in sorted(options, key=lambda x: (
            -x[0][0][0], x[1]['net'], x[1]['layer'], x[1]['path'])):
        if time.monotonic() >= deadline-3:
            break
        net, face = chain['net'], chain['layer']
        skip = set(chain['ids'])
        if not _clear(board, router, items, chain['path'], chain, skip, same_net=by_net[net]):
            continue
        for _, path in choices:
            if time.monotonic() >= deadline-3:
                return report
            # No two edits may share a neighbourhood on the same layer.
            x,y,r,b = _box([*path, *chain['path']])
            if any(face == layer and not (r+MM < left or right+MM < x or
                                          b+MM < top or bottom+MM < y)
                   for layer,left,top,right,bottom in regions):
                continue
            if _clear(board, router, items, path, chain, skip, same_net=by_net[net]):
                selected.append((chain, role, path))
                regions.append((face,x,y,r,b))
                break

    if not selected or time.monotonic() >= deadline-2:
        return report
    skip = {u for c,_,_ in selected for u in c['ids']}
    legs = [(c['layer'],c['net'],c['width'],path) for c,_,path in selected]
    trial = projected_tracks(tracks, skip, legs)
    after = RouteIndex(trial).summary(trial)
    if not improves(before, after) or time.monotonic() >= deadline:
        return report

    for chain, role, path in selected:
        for uid in chain['ids']:
            board.Delete(items[uid])
            roles.pop(uid, None)
            if uid in original:
                removed.add(uid)
        for t in _install(board, path, chain):
            if role is not None:
                roles[t.m_Uuid.AsString()] = role
        report['changes'].append(dict(net=chain['net'], layer=board.GetLayerName(chain['layer']),
                                      before=chain['path'], after=path))
    report['after'] = after
    return report


def refine(board, field, *, owned, protected, deadline, cfg=None):
    state = snapshot(board)
    work = list(_work(board, state, field, owned, protected))
    from .shared_turns import stable_runs
    keep = stable_runs({u: state['tracks'][u] for u,role in field['roles'].items()
                        if role.endswith('_access') and state['tracks'][u]['class']=='PCB_TRACK'})
    names = {t['net'] for t in state['tracks'].values()}
    neighbors = UniformNeighbors(_runs(state['tracks'], names), eligible_nets=names,
                                 min_edge_gap=0, min_run_nm=1000000, preferred_edge_gap_nm=200000)
    deferred = [z.m_Uuid.AsString() for z in board.Zones() if not z.GetIsRuleArea() and not z.IsLocked()]
    router = LocalRouter(board, deadline=deadline, compact=True, deferred_zone_ids=deferred)
    items = {t.m_Uuid.AsString(): t for t in board.GetTracks()}
    by_net = defaultdict(list)
    for t in items.values():
        by_net[t.GetNetname()].append(t)
    pad_radii = {}
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            if (pad.GetShape() in (p.PAD_SHAPE_RECT, p.PAD_SHAPE_ROUNDRECT)
                    and xy(pad.GetOffset()) == (0, 0) and not pad.GetDrillSize().x):
                for face in (p.F_Cu, p.B_Cu):
                    if pad.IsOnLayer(face):
                        pad_radii[pad.GetNetname(), face, xy(pad.GetPosition())] = min(xy(pad.GetSize())) // 2
    rewrites, removed, roles = [], set(), {}
    # At a shared pad the shorter arm often loops across the through route.
    # Straightening it first frees the longer arm without ignoring its copper.
    def priority(item):
        chain = item[1]
        return chain['net'], chain['layer'], len(chain['path']), chain['path']

    for role, chain, pads in sorted(work, key=priority):
        if time.monotonic() >= deadline:
            raise TimeoutError('Corner cleanup expired')
        net, face, width = chain['net'], chain['layer'], chain['width']
        old, ids = chain['path'], set(chain['ids'])
        # Keep the original spatial index until every candidate has been checked.
        # Old foreign traces remain conservative obstacles. New ones are indexed too.
        skip = removed | ids
        # A previous lead can stop slightly off centre inside the same pad.
        # Ignore overlap only where the new track fits fully inside that pad.
        caps = [(q, r-width//2) for q in (old[0], old[-1])
                if (r := pad_radii.get((net, face, q), 0)) > width//2]
        def coverage(points):
            return sum(neighbors.coverage(a, b, face, net, width)
                       for a, b in zip(points, points[1:]))
        for path in alternatives(old, width, coverage, pads):
            if not keep(net, face, path, old):
                continue
            if not _clear(board, router, items, path, chain, skip, caps=caps, same_net=by_net[net]):
                continue
            removed.update(ids)
            for t in _install(board, path, chain):
                router.index(t)
                uid = t.m_Uuid.AsString()
                items[uid] = t
                by_net[net].append(t)
                if role is not None:
                    roles[uid] = role
            rewrites.append(dict(net=net, layer=board.GetLayerName(face), before=old, after=path,
                                 saved_nm=round(shape_score(old, 0) - shape_score(path, 0))))
            break
    for uid in removed:
        board.Delete(items[uid])
    aligned = set()
    bundles = _align(board, field, owned, protected, removed, roles, deadline, deferred,
                     aligned=aligned)
    # Reread live chains after a joint move. Adjacent elbows can share IDs
    # until that point, and the same bend can be visible from either end.
    while True:
        changed = _align(board, field, owned, protected, removed, roles, deadline,
                         deferred, aligned=aligned, pairs=True)
        if not changed:
            break
        bundles.extend(changed)
    contacts = _prune(board, state['tracks'], field, owned, protected, removed, roles)
    carries = []
    # Rotated layouts have a separate local-frame pass below.
    if not field.get('frame_pads') and deadline-time.monotonic()>10:
        carries = _continue_feeders(board,field,owned,protected,removed,roles,
                                    min(deadline-6,time.monotonic()+9),deferred)
    tilted, continued, transitions = [], [], []
    routes = None
    if not field.get('frame_pads') and deadline-time.monotonic() > 12:
        until = min(deadline-6, time.monotonic()+18)
        routes = _whole_routes(board, field, owned, protected, removed, roles,
                               until, deferred, state['tracks'])
        # A nearby alternative may now follow a newly accepted rail. Refresh
        # the physical index after the first batch, keeping its verified score.
        if routes['changes'] and time.monotonic()+4 < until:
            second = _whole_routes(board, field, owned, protected, removed, roles,
                                   until, deferred, state['tracks'], routes['after'])
            routes['after'] = second['after']
            routes['changes'].extend(second['changes'])
            routes['proposed'] += second['proposed']
    if field.get('frame_pads'):
        from .tilted_native import align, extend
        fresh = {t.m_Uuid.AsString() for t in board.GetTracks()} - state['tracks'].keys()
        tilted = align(board, field, owned | fresh, protected, removed, roles, deadline-3, deferred)
        fresh = {t.m_Uuid.AsString() for t in board.GetTracks()} - state['tracks'].keys()
        continued, transitions = extend(board, field, owned | fresh, protected, removed,
                                        roles, deadline-3, deferred)
        removed.intersection_update(state['tracks'])
    rgb, shared, trunk = [], None, None
    if not field.get('frame_pads') and deadline-time.monotonic() > 8:
        from .cross_bank_native import extend as merge_bank
        from .rgb_templates import connect
        from .route_cohesion import RouteIndex

        # Only released, generated paths may move. Re-read ownership after
        # previous passes, since their intermediate objects have new IDs.
        original = state['tracks'].keys()
        live = snapshot(board)['tracks']
        eligible = (owned | (live.keys()-original)) - protected - field['prerequisite_tracks'].keys()
        bindings = {**field['roles'], **roles}
        rgb = connect(board, live, eligible-bindings.keys(), deferred, deadline-6)
        if rgb:
            changed = {move['net'] for move in rgb}
            removed.update(u for u,t in live.items() if u in original and t['net'] in changed)
        from .trunk_native import join
        planned = join(board, bindings, eligible, deferred, min(deadline-8,time.monotonic()+16), cfg or {})
        mixed = planned or merge_bank(board, bindings, eligible, deferred, min(deadline-4,time.monotonic()+6))
        if mixed:
            info, skip, added = mixed
            if planned:
                trunk = info
            else:
                shared = info
            removed.update(original & skip)
            for u in skip:
                roles.pop(u, None)
            roles.update(added)
        if routes is not None and (rgb or mixed):
            live = snapshot(board)['tracks']
            routes['after'] = RouteIndex(live).summary(live)
    if removed:
        board.BuildConnectivity()
        if board.Zones() and not p.ZONE_FILLER(board).Fill(board.Zones()):
            raise ValueError('Corner cleanup plane refill failed')
    return dict(candidates=len(work), rewrites=rewrites, bundles=bundles, contacts=contacts, tilted=tilted,
                continued=continued, row_transitions=transitions, carries=carries,
                whole_routes=routes, rgb_templates=rgb, shared_diagonal=shared, mixed_trunk=trunk), removed, roles
