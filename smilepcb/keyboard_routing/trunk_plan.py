"""Plan mixed pin-bank corridors before assigning logical signals to GPIOs."""
from math import sqrt
from statistics import median


def plan_lanes(runways, rows, columns, row_targets, pin_xy, targets, center, *,
               field_points=None, column_nets=()):
    """Choose adjacent pads and a signed diagonal family in controller space.

    The lateral field fixes the column pitch. Reserve the next two parallel
    lines on its inner or outer edge. The native pass may translate the
    family to the surviving column turn, but may not permute the two pins.
    """
    cx, cy = center
    if not columns or not row_targets:
        return []
    sy = 1 if median(targets[n][1] for n in row_targets.values()) > cy else -1
    plans = []
    for side, sx in (('W', -1), ('E', 1)):
        arm = runways.get('arms', {}).get(side, {})
        pins = [g for g in arm.get('pins', ()) if g in columns]
        if len(pins) < 3:
            continue
        coords = sorted(pin_xy[g][1] for g in pins)
        pitch = round(median(b-a for a,b in zip(coords, coords[1:])))
        reach = abs(arm['x'] - arm['start'])
        if pitch < 2 or reach < 6*pitch:
            continue
        windows = []
        if field_points:
            from .field_gate import field_windows
            windows = field_windows(field_points, column_nets, center, (sx,sy),
                                    abs(arm['x']-cx), pitch)
        for edge, group in rows:
            if edge not in ('N', 'S') or len(group) < 2:
                continue
            outside = (edge=='S') != (sy>0)
            order = sorted(group, key=lambda g: -sx*(pin_xy[g][0]-cx))
            for a,b in zip(order,order[1:]):
                if abs(abs(pin_xy[a][0]-pin_xy[b][0])-pitch)>2:
                    continue
                # A pair coming around the far side must leave the local
                # row beside the controller free to connect without a detour.
                if any((targets[row_targets[g]][1]-cy)*sy <= 8*pitch for g in (a,b)):
                    continue
                corner = min(sx*(pin_xy[g][0]-cx) for g in (a,b))
                if corner<=0:
                    continue
                sign = 1 if outside else -1
                offsets = [sign*round(i*sqrt(2)*pitch) for i in (1,2)]
                # Prefer pin pairs with room for a second common turn.
                # Retain the original ranking when no switch rank is usable.
                far = min(sy*(targets[row_targets[g]][1]-cy) for g in (a,b))
                usable = [w for w in windows if min(w['y_nm'],far) > reach+6*pitch
                          and w['x_nm'][1]-corner > reach//2+2*pitch]
                plans.append(dict(side=side, edge=edge, direction=[sx,sy],
                    **({'field_windows':usable} if usable else {}),
                    column_gpios=pins, row_gpios=[a,b], pitch_nm=pitch,
                    offsets_nm=offsets, shoulder_nm=reach, outside=outside,
                    priority=[len(pins),corner,reach]))
    return sorted(plans, key=lambda q:(bool(q.get('field_windows')),q['priority']), reverse=True)


def order_rows(chunks, signals, pin_xy, targets, center):
    """Peel the closest row on the exposed side of each perpendicular bank."""
    result = {}
    i = 0
    for edge, group in chunks:
        rows = signals[i:i+len(group)]
        i += len(rows)
        pins = list(group)
        if edge in ('N', 'S') and len(rows)>1:
            heading = 1 if edge=='S' else -1
            near = median(pin_xy[g][0] for g in group)
            right = median(targets[n][0] for n in rows)>near
            toward = median(targets[n][1] for n in rows)>center[1]
            pins.sort(key=lambda g:pin_xy[g][0], reverse=right==((heading>0)==toward))
            rows.sort(key=lambda n:(targets[n][1]*(1 if toward else -1),n))
        result.update(zip(pins,rows))
    return result
