"""Plan the key field before placing the controller. Recheck retained copper
against the actual USB, MCU, LED chain and power obstacles before admission.
"""
from collections import defaultdict
from heapq import heappop, heappush
import time

from .core_pose_geometry import _turn


def intersects(track, box, clearance):
    """Clip the centreline to an expanded window, including diagonal runs."""
    _, _, x, y, a, b, width = track
    grow = clearance + (width + 1) // 2
    low, high = 0., 1.
    for start, end, lo, hi in zip((x, y), (a, b), box[:2], box[2:]):
        if start == end:
            if not lo-grow <= start <= hi+grow:
                return False
            continue
        t, u = (lo-grow-start)/(end-start), (hi+grow-start)/(end-start)
        low, high = max(low, min(t, u)), min(high, max(t, u))
        if high < low:
            return False
    return True


def probe_escape(tracks, supplies, clearance, *, axis, sign, start, end, center, radius, pitch):
    """Cheap monotone corridor search through the *draft*, never copper admission.

    Sweep the full pair envelope in pitch-sized steps, allowing 45 degree
    offsets. Provisional supply segments may move when the LED order is
    finalized. Vias, including supply vias, and matrix trunks stay fixed.
    """
    count = (abs(end-start)+pitch-1)//pitch
    def window(i, j, k, l):
        x = sorted((start + sign*min(n*pitch, abs(end-start)) for n in (i,k)))
        y = (center + min(j,l)*pitch-radius, center + max(j,l)*pitch+radius)
        a,b = (y,x) if axis else (x,y)
        return a[0], b[0], a[1], b[1]

    reach = max(1, radius//pitch)
    region = window(0,-reach,count,reach)
    hard, soft = [], []
    for t in tracks:
        if intersects(t,region,clearance):
            (soft if t[1]!='*' and t[0] in supplies else hard).append(t)
    queue = [(0,0,0,0,())]
    visited = set()
    while queue and len(visited)<128:
        shifts,_,i,j,moved = heappop(queue)
        if (i,j) in visited:
            continue
        visited.add((i,j))
        if i==count:
            return dict(open=True, lateral_steps=shifts, movable=list(moved), expanded=len(visited))
        for delta in (0,-1,1):
            k = j+delta
            if abs(k)>reach:
                continue
            box = window(i,j,i+1,k)
            if any(intersects(t,box,clearance) for t in hard):
                continue
            touched = tuple(sorted(set(moved) | {t[0] for t in soft if intersects(t,box,clearance)}))
            heappush(queue,(shifts+abs(delta),len(touched),i+1,k,touched))
    return dict(open=False, expanded=len(visited))


class Draft:
    def __init__(self, tracks, families, supplies, clearance):
        self.by_face = defaultdict(list)
        self.supplies = set(supplies)
        self.fixed = set(families) | self.supplies
        self.lookahead = False
        self.alternative = False
        for t in tracks:
            self.by_face[t[1]].append(t)
        self.clearance = clearance
        self.options = []

    def conflicts(self, face, box, *, structural=False):
        # A via blocks both faces. In the wider connector approach, a
        # single signal can bridge locally more cheaply than an entire rail.
        return sorted({t[0] for layer in (face, '*') for t in self.by_face[layer]
                       if (not structural or layer == '*' or t[0] in self.fixed)
                       and intersects(t, box, self.clearance)})

    def evaluate(self, pose, plan, *, face, usb, center, pitch, key_pitch):
        if not plan or plan.get('paired_lanes', 0) < 2 or len(usb) != 2:
            return None
        arms = plan['arms']
        occupied = {}
        for direction, arm in arms.items():
            left, right = sorted((arm['x'], arm['start']))
            occupied[direction] = self.conflicts(face, (left, arm['top'], right, arm['bottom']))
        axis = int(abs(usb[0][1]) > abs(usb[0][0]))
        sign = 1 if usb[0][axis] > 0 else -1
        radius = max(abs(q[1-axis]) for q in usb) + pitch
        u, v = center[axis], center[1-axis]
        along = sorted((u + usb[0][axis], u + sign * (key_pitch * 2 // 3)))
        across = (v - radius, v + radius)
        a, b = (across, along) if axis else (along, across)
        occupied['connector'] = self.conflicts(face, (a[0], b[0], a[1], b[1]), structural=True)
        lane_count = plan['paired_lanes']
        # Never trade two viable banks for an empty patch at a board edge.
        score = [-lane_count, sum(bool(occupied[d]) for d in arms),
                 len(occupied['connector']), sum(len(occupied[d]) for d in arms)]
        record = dict(face=face, origin_nm=list(pose['origin_nm']), rotation_deg=pose['rotation_deg'],
                      paired_lanes=lane_count, crossed=occupied, score=score)
        if self.lookahead:
            threats = (t for layer in (face,'*') for t in self.by_face[layer]
                       if layer=='*' or t[0] in self.fixed)
            probe = probe_escape(threats,self.supplies,self.clearance,axis=axis,sign=sign,
                                 start=u+usb[0][axis],end=u+sign*(key_pitch*2//3),
                                 center=v,radius=radius,pitch=pitch)
            # Compare bank capacity first. A straight exit crossing only
            # movable draft tracks ties a straight exit on the opposite face.
            record.update(probe=probe, probe_score=[*score[:2],int(not probe['open']),
                          probe.get('lateral_steps',0), score[3], 0 if probe['open'] else score[2]])
        self.options.append(record)
        return record

    def order(self, ranked, runways, core, baseline, key_pitch, pitch):
        if not ranked or not runways:
            return {}
        from smilepcb.native_worker import p
        chip = next(f for f in core if hasattr(f, 'Pads') and f.GetReference() == 'U_MCU')
        face = 'F.Cu' if chip.GetLayer() == p.F_Cu else 'B.Cu'
        pos = chip.GetPosition()
        offset = (pos.x-baseline['origin_nm'][0], pos.y-baseline['origin_nm'][1])
        usb = [(d.GetPosition().x-pos.x, d.GetPosition().y-pos.y)
               for d in chip.Pads() if d.GetNetname() in ('USB_DM', 'USB_DP')]
        scores = {}
        for q in ranked:
            delta = q['rotation_deg'] - baseline['rotation_deg']
            center = tuple(a+b for a,b in zip(q['origin_nm'], _turn(offset, delta)))
            row = self.evaluate(q, runways(q), face=face, center=center, key_pitch=key_pitch,
                                pitch=pitch, usb=[_turn(z, delta) for z in usb])
            if row:
                scores[id(q)] = row
        leader = scores.get(id(ranked[0]))
        if leader and any(leader['score'][1:]):
            metric = 'probe_score' if self.lookahead else 'score'
            ranked.sort(key=lambda q: scores[id(q)][metric] if id(q) in scores else [0])
        return scores


def route_draft(board, cfg, p, deadline, profile, *, retain=None):
    """Use only the actual switch field, provisional LED order and process rules."""
    from smilepcb.keyboard_phases import ordered_nets
    from smilepcb.keyboard_routing.generation import generation_profile
    from smilepcb.keyboard_routing.field import build_field
    from smilepcb.keyboard_routing.matrix import KeyboardRouter
    from smilepcb.keyboard_routing.matrix_layers import select_board_matrix_layers
    from smilepcb.keyboard_routing.modules import connect_key_modules, seed_key_data_access
    from smilepcb.keyboard_routing.native_graph import copper_graph, route_components
    from smilepcb.native_worker import snapshot

    started = time.monotonic()
    before = snapshot(board)
    if before['tracks'] or any(f.GetReference() == 'U_MCU' for f in board.GetFootprints()):
        raise ValueError('Draft requires the pristine field before controller import')
    report = dict(complete=False)
    try:
        with generation_profile(profile):
            phases = dict(ordered_nets(cfg))
            families = {n: r for r in ('rows', 'columns') for n in phases[r]}
            # A local LED via changes the pad exit available to the supply.
            # Retained drafts must use the same order as component corridors.
            for operation in (('data_ports','local') if retain is not None else ('local','data_ports')):
                if operation == 'local':
                    stage = connect_key_modules(board, cfg, deadline=deadline, via_to_smd_clearance_nm=200000)
                elif cfg['layout'].get('rgb'):
                    stage = seed_key_data_access(board, cfg, deadline=deadline)
                else:
                    continue
                report[operation] = stage['connections']
                if not stage['accepted']:
                    return None, report
            layers = select_board_matrix_layers(board, cfg, families, faces=(p.F_Cu,p.B_Cu),
                                                preferred_row_layer=p.B_Cu, deadline=deadline)
            field = build_field(board, cfg, row_layer=layers['row_layer'],
                                column_layer=layers['column_layer'], deadline=deadline)
            report['field_groups'] = field['field_groups']
            if not field['complete']:
                return None, report
            supplies = {net for part in cfg['parts'] if part['region'] == 'rgb'
                        for net in part['nets'].values() if net.startswith('+')}
            rules = board.GetDesignSettings()
            order = [('data', set(phases['rgb'][1:])), ('supply', supplies)]
            for group, nets in (reversed(order) if retain is not None else order):
                if not nets:
                    continue
                router = KeyboardRouter(board, deadline=min(deadline, time.monotonic()+26),
                                        compact=True, track_width_nm=rules.m_TrackMinWidth)
                router.grid_step = 500000
                router.connection_budget_s = router.search_budget_s = .35
                router.heuristic_weight = 3
                if retain is not None:
                    router.draft_links = retain.links
                report[group] = route_components(board, router, set(nets), finer_grid_steps=())
            # The first LED still needs its controller. Only the inter-key
            # data links are independent of that attachment.
            required = set(families) | supplies | set(phases['rgb'][1:])
            graph = copper_graph(board, required, deadline, include_zones=False)
            roots = defaultdict(set)
            for i, node in enumerate(graph['nodes']):
                if isinstance(node['item'], p.PAD):
                    roots[node['net']].add(graph['find'](i))
            report['unresolved'] = sorted(net for net in required if len(roots[net]) != 1)
            if report['unresolved']:
                return None, report
            tracks = []
            for item in board.GetTracks():
                via = item.GetClass() == 'PCB_VIA'
                a, b = item.GetStart(), item.GetEnd()
                tracks.append((item.GetNetname(), '*' if via else board.GetLayerName(item.GetLayer()),
                               a.x, a.y, b.x, b.y, item.GetWidth(p.F_Cu) if via else item.GetWidth()))
            report.update(complete=True, objects=len(tracks))
            if retain is not None:
                retain.capture(cfg, field, layers, phases['rgb'], supplies)
            return Draft(tracks, families, supplies, rules.m_MinClearance), report
    except TimeoutError:
        report['timeout'] = True
        return None, report
    finally:
        for item in list(board.GetTracks()):
            board.Delete(item)
        board.BuildConnectivity()
        if snapshot(board) != before:
            raise ValueError('Field preview did not restore the original assembly')
        report['elapsed_s'] = time.monotonic() - started


def retained_draft(board,cfg,p,deadline,profile,project):
    """Estimate the LED lead near the last key row, then restore exact mounts."""
    from copy import deepcopy
    from smilepcb.native_worker import snapshot
    from smilepcb.keyboard_placement import rgb_chain
    from smilepcb.keyboard_routing.retained_field import RetainedField
    from .final_led_placement import native_data_offsets,orient_final_led_chain

    original = snapshot(board)
    store = RetainedField(board)
    model = deepcopy(cfg)
    layout = model['layout']
    saved = []
    try:
        if layout.get('rgb'):
            width,_ = layout['size_mm']
            positions = [key['center_mm'] for key in layout['keys']]
            lead = (width/2, max(t[1] for t in positions))
            order,_ = rgb_chain(layout,lead)
            layout['rgb_order'] = order
            lookup = {f.GetReference():f for f in board.GetFootprints()}
            parts = {a['ref']:a for a in model['parts']}
            for index,key in enumerate(order):
                ref='LED'+str(key)
                fp=lookup[ref]
                saved.append((fp,fp.GetOrientationDegrees(),[(d,d.GetNet()) for d in fp.Pads() if d.GetNumber()]))
                pins=parts[ref]['nets']
                pins['3']='RGB_'+str(index)
                pins['2']='RGB_'+str(index+1) if index+1<len(order) else 'NC_RGB_END'
                for d in fp.Pads():
                    if d.GetNumber():
                        d.SetNet(board.FindNet(pins[d.GetNumber()]))
            orient_final_led_chain(board,model,lookup,p=p,deadline=deadline,
                data_offsets=native_data_offsets(project,p=p),lead_nm=tuple(round(q*1e6) for q in lead))
            board.BuildConnectivity()
        draft,report=route_draft(board,model,p,deadline,profile,retain=store)
        if layout.get('rgb'):
            report.update(provisional_order=layout['rgb_order'],lead_mm=lead)
        return draft,report,store if draft is not None else None
    finally:
        for fp,angle,pads in saved:
            delta=angle-fp.GetOrientationDegrees()
            if delta:fp.Rotate(fp.GetPosition(),p.EDA_ANGLE(delta,p.DEGREES_T))
            for d,net in pads:d.SetNet(net)
        board.BuildConnectivity()
        if snapshot(board)!=original:
            raise ValueError('Draft changed the original LED assembly')


def choose_face(board, core, baseline, first, draft, search, deadline):
    """Test the opposite face only when the preferred escape cuts a draft route."""
    from smilepcb.native_worker import p, snapshot
    from .core_pose_native import _move_packed_core
    from .transfer import mirror_items

    pose, report = first
    fit = report.get('field_fit')
    if not fit or not any(fit['score'][1:]) or deadline - time.monotonic() < 5:
        return pose, report, False

    def flip_at_origin():
        point = p.VECTOR2I(*baseline['origin_nm'])
        for item in core:
            item.Move(p.VECTOR2I(-point.x, -point.y))
        mirror_items(core)
        for item in core:
            item.Move(point)

    before = snapshot(board)
    _move_packed_core(core, pose, baseline)
    flip_at_origin()
    try:
        other, proof = search(draft)
    except TimeoutError:
        other, proof = None, {}
    alt = proof.get('field_fit')
    metric = 'probe_score' if draft.lookahead else 'score'
    if other and alt and alt[metric] < fit[metric]:
        draft.alternative = bool(draft.lookahead and fit['probe']['open'] and not fit['score'][1])
        return other, proof, True
    draft.alternative = bool(draft.lookahead and other and alt and alt['probe']['open'] and not alt['score'][1])
    if other:
        _move_packed_core(core, other, baseline)
    flip_at_origin()
    _move_packed_core(core, baseline, pose)
    if snapshot(board) != before:
        raise ValueError('Mirrored field proposal did not restore the accepted core')
    return pose, report, False
