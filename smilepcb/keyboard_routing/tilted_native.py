"""Align complete column / LED cohorts in the existing disposable corner trial."""
import re
import time
from collections import defaultdict

from smilepcb.native_worker import p, snapshot
from .bundle_geometry import _distance
from .bundle_polish import extract_chains, _joins_clear, retained_contacts_clear
from .local_router import LocalRouter, vec
from .tilted_bundles import edges, guides, groups, proposals, preserves_pairs
from .via_junction_polish import _pad_contacts_clear


def _safe(board, router, items, moves, lift):
    # Old group segment IDs alone are lifted. New lanes must also clear one
    # another, including the miters and both breakouts, at true copper width.
    for i, m in enumerate(moves):
        net, face, width = m['net'], m['layer'], m['width']
        path = m['new']
        for peer in moves[:i]:
            gap = max(router.minimum_clearance, router.net_clearances.get(net,0),
                      router.net_clearances.get(peer['net'],0))
            required = gap + (width+peer['width'])/2
            if any(_distance(a,b,c,d) < required for a,b in edges(path) for c,d in edges(peer['new'])):
                return False
        for a,b in edges(path):
            shape = p.SHAPE_SEGMENT(vec(a),vec(b),width)
            if any(uid not in lift for uid in router.collisions(shape,face,net)):
                return False
        local = [t for t in items.values() if t.GetNetname()==net]
        if not (_joins_clear(board,path,face,net,lift,local,incumbent=m['path'])
                and _pad_contacts_clear(board,path,face,net,width,router)
                and retained_contacts_clear(board,path,face,net,width,ignored_ids=lift,
                                             oracle=router,track_items=items)):
            return False
    return True


def align(board, field, owned, protected, removed, roles, deadline, deferred):
    refs = list(guides(field))
    if not refs:
        return []
    tracks = snapshot(board)['tracks']
    live = {**field['roles'], **roles}
    # The caller runs after shortcut and contact pruning. Some unlocked
    # segments have just been created in that same transaction.
    eligible, movable = _eligible(tracks, live, owned, protected, field)
    chains = extract_chains(board, eligible_nets={tracks[u]['net'] for u in movable},
                            protected_ids=tracks.keys()-movable, deadline=deadline,
                            deferred_zone_ids=deferred,max_points=128)
    # A simplified chain no longer has a bijection from edges to saved IDs.
    chains = [c for c in chains if len(c['path'])==len(c['ids'])+1]
    queue = []
    for ref in refs:
        if time.monotonic() >= deadline:
            return []
        for group in groups(ref,chains):
            for score,moves,base,pitch in proposals(ref,group):
                queue.append((score,moves,ref,base,pitch))
    return _apply(board, tracks, live, eligible, queue, removed, roles, deadline, deferred)


def _eligible(tracks, live, owned, protected, field):
    eligible = {u for u,t in tracks.items() if not t['locked'] and t['class']=='PCB_TRACK'
                and (live.get(u)=='column_access' or
                     u not in live and re.fullmatch(r'RGB_[0-9]+',t['net']))}
    movable = (eligible & owned) - protected - field['prerequisite_tracks'].keys()
    return eligible, movable


def extend(board, field, owned, protected, removed, roles, deadline, deferred):
    """Continue through adjacent bends, preserving the original bank and via lands."""
    from .lane_extension import continuations, bank_approaches, companions
    from .polish_geometry import chains
    from .tilted_bundles import Guide
    if time.monotonic() >= deadline:
        return [], []
    tracks = snapshot(board)['tracks']
    live = {**field['roles'], **roles}
    eligible, movable = _eligible(tracks, live, owned, protected, field)
    queue = []
    for option in continuations(field, tracks, movable):
        if time.monotonic() >= deadline:
            return [], []
        queue.append(option)
    rows = (owned - protected - field['prerequisite_tracks'].keys()) & field['frame_pads'].keys()
    rows = {u for u in rows if u in tracks and not tracks[u]['locked']
            and tracks[u]['class']=='PCB_TRACK'}
    # Allow a via-to-pad RGB launch to accompany the row. Stop at every
    # via, fixed track and branch, including same-net copper on the far face.
    led = {u:tracks[u] for u in movable if u not in live}
    anchors = set()
    for u,t in tracks.items():
        if u not in led:
            faces = (p.F_Cu, p.B_Cu) if t['class']=='PCB_VIA' else (t['layer'],)
            for face in faces:
                for q in (t['start'], t['end']):
                    anchors.add((t['net'], face, tuple(q)))
    links = chains(led, anchors)
    for saved, move, rails in bank_approaches(dict(field, roles=live), tracks, rows):
        ref = Guide(move['net'], move['layer'], *move['path'][1:3])
        row = dict(move, bank=rails)
        queue.append((saved, [row], ref, 0, 0))
        for link in companions(row, links):
            queue.append((saved, [row, link], ref, 0, 0))
    transitions = []
    separators = defaultdict(list)
    for u in rows:
        t = tracks[u]
        separators[t['net'], t['layer']].append((u, t['start'], t['end']))
    history = _apply(board, tracks, live, eligible, queue, removed, roles, deadline,
                     deferred, transitions=transitions, separators=separators)
    if led and time.monotonic() < deadline:
        history.extend(_extend_rgb(board, field, owned, protected, removed, roles, deadline, deferred))
    return history, transitions


def _extend_rgb(board, field, owned, protected, removed, roles, deadline, deferred):
    from .tilted_rgb import rgb_continuations

    tracks = snapshot(board)['tracks']
    live = {**field['roles'], **roles}
    eligible, movable = _eligible(tracks, live, owned, protected, field)
    led = {u for u in movable if u not in live}
    if not led:
        return []
    try:
        chains = extract_chains(board, eligible_nets={tracks[u]['net'] for u in led},
                                protected_ids=tracks.keys() - led, deadline=deadline,
                                deferred_zone_ids=deferred, max_points=128)
    except TimeoutError:
        return []
    carriers = eligible | {u for u, t in tracks.items() if t['class'] == 'PCB_TRACK'
                           and live.get(u) in ('row_link', 'row_trunk', 'column_trunk')}
    queue = list(rgb_continuations(field, tracks, chains, carriers,
                                   expired=lambda: time.monotonic() >= deadline))
    return _apply(board, tracks, live, carriers, queue, removed, roles, deadline, deferred)


def _apply(board, tracks, live, eligible, queue, removed, roles, deadline, deferred,
           *, transitions=None, separators=None):
    from .corner_native import _install
    def rank(candidate):
        score,moves,ref,base,pitch = candidate
        return (-len(moves),-score,ref.net,ref.a,base,pitch,[(m['net'],m['new']) for m in moves])
    if not queue or time.monotonic() >= deadline:
        return []
    items = {t.m_Uuid.AsString():t for t in board.GetTracks()}
    router = LocalRouter(board,compact=True,deadline=deadline,deferred_zone_ids=deferred)
    # A row used as a guide must not be changed later in this batch,
    # and a retired guide must not influence subsequent moves.
    reserved, taken, history = set(), set(), []
    for score,moves,ref,base,pitch in sorted(queue,key=rank):
        if time.monotonic() >= deadline:
            break
        ids = {u for m in moves for u in m['ids']}
        if ids & (taken | reserved) or score <= 0:
            continue
        rails = (separators or {}).get((ref.net,ref.layer), ())
        guide = {u for u,a,b in rails if {tuple(a),tuple(b)} == {ref.a,ref.b}}
        guide.update(m['rgb_carrier'] for m in moves if 'rgb_carrier' in m)
        if guide & taken:
            continue
        if not _safe(board,router,items,moves,ids|taken):
            continue
        static = [(tracks[u]['net'],tracks[u]['start'],tracks[u]['end'])
                  for u in eligible-ids-taken if tracks[u]['layer']==ref.layer]
        fixed = [(a,b) for u,a,b in rails if u not in ids and u not in taken]
        if not preserves_pairs(moves, static, separators=fixed,
                               keep_long=any('rgb_carrier' in m for m in moves)):
            continue
        for uid in ids:
            board.Delete(items.pop(uid))
            roles.pop(uid,None)
            removed.add(uid)
        for m in moves:
            added = []
            for t in _install(board,m['new'],m):
                uid = t.m_Uuid.AsString()
                added.append(uid)
                router.index(t)
                items[uid] = t
                eligible.add(uid)
                tracks[uid] = dict(net=m['net'],layer=ref.layer,
                                   start=(t.GetStart().x,t.GetStart().y),end=(t.GetEnd().x,t.GetEnd().y))
                if live.get(m['ids'][0]):
                    roles[uid] = live[m['ids'][0]]
            if m.get('bank'):
                transitions.append((m['ids'], added))
        reserved.update(guide)
        taken.update(ids)
        history.append(dict(row=ref.net,layer=board.GetLayerName(ref.layer),nets=[m['net'] for m in moves],
                            offset_nm=base,pitch_nm=pitch,miter=bool(ref.lead),
                            before=[m['path'] for m in moves],after=[m['new'] for m in moves]))
    return history
