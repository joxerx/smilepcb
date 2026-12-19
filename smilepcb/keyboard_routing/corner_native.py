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


def _work(board, state, field, owned, protected, *, access_only=False):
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
            if 3 <= len(path) <= 32 and (access_only or corners(path, chain['width']) or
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


def refine(board, field, *, owned, protected, deadline):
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
    tilted, continued, transitions = [], [], []
    if field.get('frame_pads'):
        from .tilted_native import align, extend
        fresh = {t.m_Uuid.AsString() for t in board.GetTracks()} - state['tracks'].keys()
        tilted = align(board, field, owned | fresh, protected, removed, roles, deadline-3, deferred)
        fresh = {t.m_Uuid.AsString() for t in board.GetTracks()} - state['tracks'].keys()
        continued, transitions = extend(board, field, owned | fresh, protected, removed,
                                        roles, deadline-3, deferred)
        removed.intersection_update(state['tracks'])
    if removed:
        board.BuildConnectivity()
        if board.Zones() and not p.ZONE_FILLER(board).Fill(board.Zones()):
            raise ValueError('Corner cleanup plane refill failed')
    return dict(candidates=len(work), rewrites=rewrites, bundles=bundles, contacts=contacts, tilted=tilted,
                continued=continued, row_transitions=transitions), removed, roles
