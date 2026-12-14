"""Rebuild owned controller feeders around a common octilinear trunk."""

import math
import time

from .bundle_window import first_exit_distance, slice_legs


def feeder_windows(chains, ports, bounds):
    """Preserve actual source exits and the far end of each connected feeder."""
    exits = {(p['net'], tuple(p['exit_nm']), p['exit_layer']): p for p in ports}
    rows = []
    for chain in chains:
        path = chain['path']
        direct = exits.get((chain['net'], tuple(path[0]), chain['start_layer']))
        reverse = exits.get((chain['net'], tuple(path[-1]), chain['end_layer']))
        if bool(direct) == bool(reverse):
            continue
        port = direct or reverse
        source = tuple(port['exit_nm'])
        delta = tuple(a-b for a, b in zip(source, port['heading_origin_nm']))
        if (not any(delta)) or all(delta):
            continue
        heading = tuple((x > 0)-(x < 0) for x in delta)
        legs = [(face, list(map(tuple, points))) for face, points in chain['old_legs']]
        if reverse:
            legs = [(face, list(reversed(points))) for face, points in reversed(legs)]
        stop = first_exit_distance([points for _, points in legs], bounds)
        if stop < 5_000_000:
            continue
        rows.append(dict(chain, window=slice_legs(legs, 0, stop), heading=heading,
                         pad_position=source))
    return rows


def overlapping_groups(rows):
    """Offer contiguous subgroups beyond the original disjoint bank chunks."""
    from collections import defaultdict
    from .bundle_window import window_groups

    banks = defaultdict(list)
    for row in rows:
        banks[row['heading'], row['width']].append(row)
    original = window_groups(rows)
    seen = {tuple(q['net'] for q in group) for group in original}
    alternatives = []
    for (heading, _), rows in sorted(banks.items()):
        normal = (-heading[1], heading[0])
        ordered = sorted(rows, key=lambda q: sum(a*b for a,b in zip(q['pad_position'], normal)))
        for count in range(3, min(len(ordered), 6)+1):
            for i in range(len(ordered)-count+1):
                group = ordered[i:i+count]
                names = tuple(q['net'] for q in group)
                if names in seen:
                    continue
                seen.add(names)
                lateral = [sum((q['window']['target'][i]-q['pad_position'][i])*normal[i]
                               for i in range(2)) for q in group]
                alternatives.append((max(lateral)-min(lateral), -count, names, group))
    # First retain the established complete-bank candidate order. Then test
    # nearby larger subgroups before falling back to individual pairs.
    return ([group for group in original if len(group) > 2] +
            [row[-1] for row in sorted(alternatives)] +
            [group for group in original if len(group) == 2])


def shorter_axes(axis):
    """Sample earlier outlets while keeping a shared turn and a long trunk."""
    from .follow_geometry import direction

    if len(axis) < 3 or any(edge['kind'] != 'track' for edge in axis):
        return []
    headings = [direction(edge['start'], edge['end']) for edge in axis]
    first_turn = next((i for i,h in enumerate(headings) if h != headings[0]), len(axis))
    lengths = [math.dist(edge['start'],edge['end']) for edge in axis]
    total_length = sum(lengths)
    distance = 0
    since_turn = 0
    candidates = []
    for i,length in enumerate(lengths[:-1]):
        distance += length
        if i >= first_turn:
            since_turn += length
        if distance >= 5_000_000 and since_turn >= 2_500_000 and total_length-distance >= 2_000_000:
            candidates.append(axis[:i+1])
    if len(candidates) <= 4:
        return candidates
    return [candidates[round(i*(len(candidates)-1)/3)] for i in range(4)]


def later_branch_targets(group, *, max_distance):
    """Try joining a retained feeder past the first nearby bend of its tail."""
    variant = []
    for row in group:
        w = row['window']
        tail = w['suffix_legs']
        if tail and len(tail[0][1]) >= 3:
            start, corner = tail[0][1][:2]
            extra = math.dist(start,corner)
            if 500_000 <= extra <= max_distance:
                legs = w['prefix_legs']+w['body_legs']+tail
                variant.append(dict(row, window=slice_legs(legs,w['lo_nm'],w['hi_nm']+extra)))
                continue
        variant.append(row)
    return variant


def target_search_bounds(bounds, board_bounds, targets, margin):
    xs, ys = zip(*targets)
    left, top, right, bottom = bounds
    board_left, board_top, board_right, board_bottom = board_bounds
    return (max(board_left, min(left, min(xs)-margin)),
            max(board_top, min(top, min(ys)-margin)),
            min(board_right, max(right, max(xs)+margin)),
            min(board_bottom, max(bottom, max(ys)+margin)))


def _quality(tracks, nets, bounds):
    from .bundle_turns import bundle_turns
    from .role_quality import _clip, _runs, whole_board_coverage

    subset = {uid: item for uid, item in tracks.items() if item['net'] in nets}
    coverage = whole_board_coverage(subset, {'bank': nets}, bounds,
                                    min_run_nm=5_000_000)['bank']
    turns = bundle_turns(subset, nets, bounds)
    length = sum(math.dist(*pair) for row in _runs(subset, nets)
                 for pair in [_clip(row['start'], row['end'], bounds)] if pair)
    return dict(coverage_nm=coverage, shared_turns=turns['bundle_maneuvers'],
                isolated_bends=turns['isolated_bends'], length_nm=length,
                vias=sum(item['class'] == 'PCB_VIA' for item in subset.values()))


def _shape_cost(quality):
    return (quality['isolated_bends']*2_000_000 + .35*quality['length_nm'] +
            quality['vias']*500_000 - .30*quality['coverage_nm'])


def route_trunk_first(board, ports, *, column_nets, row_nets=(), protected_ids, deadline):
    """Commit complete disjoint groups and simplify their connections to the field."""
    from collections import deque
    from heapq import heappop, heappush
    from itertools import zip_longest

    from smilepcb.native_worker import snapshot
    from .attachment_shortcuts import propose
    from .cross_layer_polish import extract_spanning_chains
    from .follow_geometry import simplify
    from .obstacle_bundles import commit_obstacle_group, plan_obstacle_group, project_operations

    board_box = board.GetBoardEdgesBoundingBox()
    board_bounds = (board_box.GetLeft(), board_box.GetTop(), board_box.GetRight(), board_box.GetBottom())
    mcu = next(fp for fp in board.GetFootprints() if fp.GetReference() == 'U_MCU')
    center = mcu.GetPosition()
    bank_span = max((abs(pad.GetPosition().x-center.x) for pad in mcu.Pads()), default=0)
    radius = max(8 * bank_span, 5_000_000)
    bounds = (max(center.x-radius, board_box.GetLeft()), max(center.y-radius, board_box.GetTop()),
              min(center.x+radius, board_box.GetRight()), min(center.y+radius, board_box.GetBottom()))
    all_nets = set(column_nets) | set(row_nets)
    port_rows = [q for q in ports if q['net'] in all_nets]
    before = snapshot(board)
    protected = set(protected_ids) | {u for u, item in before['tracks'].items() if item['locked']}
    protected.update(u for q in port_rows for u in q['added_ids'])
    stop = deadline - 5
    report = dict(accepted=False, attempts=[], bounds_nm=bounds, bundles=[])
    if stop - time.monotonic() < 8:
        return dict(report, reason='No planning and commit reserve')
    try:
        chains = extract_spanning_chains(board, eligible_nets=all_nets,
                                         protected_ids=protected, deadline=stop)
    except TimeoutError:
        return dict(report, reason='Feeder inventory deadline')
    windows = feeder_windows(chains, port_rows, bounds)
    families = (set(column_nets), set(row_nets))
    menus = [overlapping_groups([q for q in windows if q['net'] in nets]) for nets in families]
    # Alternate roles after the leading column candidates so row outlets get
    # their own opportunity under the same absolute deadline.
    pending = deque((families[i],group,bounds) for pair in zip_longest(*menus)
                    for i,group in enumerate(pair) if group)
    retries = []
    ordinary_stop = stop - 50
    accepted_nets = set()
    while stop - time.monotonic() >= 1:
        if pending and (not retries or ordinary_stop - time.monotonic() >= 1):
            family,group,search_bounds = pending.popleft()
        elif retries:
            _, _, family,group,search_bounds = heappop(retries)
        else:
            break
        expanded = search_bounds != bounds
        names = {row['net'] for row in group}
        if names & accepted_nets:
            continue
        trial = dict(nets=sorted(names))
        if expanded:
            trial['target_search_bounds_nm'] = search_bounds
        report['attempts'].append(trial)
        entry = snapshot(board)
        initial = _quality(entry['tracks'], family, bounds)

        def gate(_, tracks):
            candidate = _quality(tracks, family, bounds)
            extra_vias = max(0, candidate['vias']-initial['vias'])
            return (candidate['coverage_nm'] >= initial['coverage_nm']+1_000_000*(1+extra_vias)
                    and (candidate['shared_turns'] > initial['shared_turns'] or
                         candidate['shared_turns'] == initial['shared_turns'] and
                         candidate['isolated_bends'] <= initial['isolated_bends']))

        def plan_with(axes, until, *, targets=group, limits=search_bounds):
            return plan_obstacle_group(board, targets, bounds=limits, preferred_layer=mcu.GetLayer(),
                protected_ids=protected, deadline=until, candidate_gate=gate, candidate_axes=axes)

        try:
            plan = plan_with(None, min(stop, time.monotonic()+(9 if expanded else 7)))
        except TimeoutError:
            trial['reason'] = 'Bundle search deadline'
            continue
        if not plan['planned']:
            trial.update(reason=plan['reason'], failures=plan.get('failures', {}),
                         connection_failures=plan.get('connection_failures', {}))
            if not expanded and trial['failures'].get('target-attachment'):
                # Crop edges select which copper we own. Give a failed tail
                # room to reach that same terminal from past the crop edge.
                targets = [row['window']['target'] for row in group]
                limits = target_search_bounds(bounds, board_bounds, targets, 3_000_000)
                if limits != bounds:
                    # A compact group of aligned targets needs fewer crossing
                    # tails than a spread-out group from the same pad bank.
                    xs, ys = zip(*targets)
                    span = math.hypot(max(xs)-min(xs), max(ys)-min(ys))
                    heappush(retries, (span/(len(group)-1), len(report['attempts']), family,group,limits))
            continue

        def quality(candidate):
            return _quality(project_operations(entry['tracks'], candidate['removed_ids'],
                                               candidate['operations']), family, bounds)

        first = quality(plan)
        axis_choices = shorter_axes(plan['axis'])
        # Keep the first complete route as incumbent. Earlier release is
        # useful only if its complete copper is cleaner after reattachment.
        selected = first
        for axis in axis_choices:
            if stop - time.monotonic() < 2:
                break
            try:
                alternative = plan_with([axis], min(stop, time.monotonic()+2.5))
            except TimeoutError:
                continue
            if alternative['planned']:
                measured = quality(alternative)
                if _shape_cost(measured) < _shape_cost(selected):
                    plan, selected = alternative, measured
        if stop-time.monotonic() >= 1:
            polished = propose(board, plan, protected_ids=protected, deadline=stop)
            if polished['accepted']:
                candidate = polished['plan']
                measured = quality(candidate)
                if gate(entry['tracks'], project_operations(entry['tracks'], candidate['removed_ids'],
                                                            candidate['operations'])) and _shape_cost(measured) < _shape_cost(selected):
                    plan, selected = candidate, measured
                    trial['branch_shortcuts'] = len(polished['rewrites'])
        later = later_branch_targets(group,max_distance=3*bank_span)
        moved_targets = [{'net':a['net'], 'from_nm':a['window']['target'], 'to_nm':b['window']['target']}
                         for a,b in zip(group,later) if a is not b]
        if moved_targets and stop-time.monotonic() >= 2:
            points = [q['to_nm'] for q in moved_targets]
            limits = target_search_bounds(search_bounds, board_bounds, points, bank_span)
            try:
                alternative = plan_with([plan['axis']], min(stop,time.monotonic()+5), targets=later, limits=limits)
            except TimeoutError:
                alternative = {'planned':False}
            if alternative['planned']:
                measured = quality(alternative)
                if _shape_cost(measured) < _shape_cost(selected):
                    plan, selected = alternative, measured
                    trial['moved_branch_targets'] = moved_targets
        trial.update(first_quality=first, selected_quality=selected)
        outcome = commit_obstacle_group(board, plan, protected_ids=protected,
                                        deadline=deadline, quality_gate=gate)
        if not outcome['accepted']:
            trial['reason'] = outcome['reason']
            continue
        axis = plan['axis']
        points = [axis[0]['start'], *(edge['end'] for edge in axis)]
        record = dict(outcome, nets=sorted(names), pitch_nm=plan['pitch_nm'], axis_nm=simplify(points),
                      axis_length_mm=sum(math.dist(a,b)/1e6 for a,b in zip(points,points[1:])),
                      axis_layers=sorted({edge['layer'] for edge in axis}), before_quality=initial, after_quality=selected,
                      moved_branch_targets=trial.get('moved_branch_targets', []))
        report['bundles'].append(record)
        accepted_nets.update(names)
        protected.update(outcome['new_ids'])

    if not report['bundles']:
        if snapshot(board) != before:
            raise ValueError('Rejected trunk-first search changed the incumbent')
        return dict(report, reason='No complete improving common trunk')
    first = report['bundles'][0]
    return dict(report, accepted=True, nets=sorted(accepted_nets), pitch_nm=first['pitch_nm'],
                axis_nm=first['axis_nm'], axis_length_mm=first['axis_length_mm'])
