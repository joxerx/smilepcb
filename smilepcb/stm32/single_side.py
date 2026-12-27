"""Back-side population of the regular STM32 + switched Mini-E cell.

All dimensions are in the controller frame (mm). No change to the chosen
controller origin, field, connector, stabilizers or pin assignment.
"""
from ..keyboard_routing.spine_plan import SpineUnavailable, bank_offset, span


def placement(cfg):
    spec, layout = cfg['spine_plan'], cfg['layout']
    if spec.get('inset') or not layout['rgb']:
        raise SpineUnavailable('Bottom SMT needs a regular switched-RGB bay')
    ox, oy = spec['center']
    # Reserve the east bank, then two SOT-23 groups with their own 0402
    # courtyards. A socket or stabilizer may stop the bay before the edge.
    bank = max((bank_offset(b['index']) for b in spec['banks']
                if b['side'] == 1), default=0)
    left = max(9.65, bank + .85)
    right = layout['size_mm'][0] - ox
    for key in layout['keys']:
        x, y = key['center_mm']
        if abs(y - oy) > 10:
            continue
        walls = [(x, 7.3)]
        half = span(key['size_u'][0])
        if half:
            walls.extend(((x - half, 2.5), (x + half, 2.5)))
        for center, radius in walls:
            if center > ox:
                right = min(right, center - radius - ox)
    buf = left + 4.35
    power = buf + 9.0
    limit = power + 4.25
    if limit > right:
        raise SpineUnavailable('Not enough clearance for the bottom RGB drivers')

    y = -.45
    return {
        'C_VBAT': (-4.72, -5.48, 0),
        'C_IO2_BULK': (-5.95, 6.85, 90),
        'R_BOOT': (-4.65, -7.62, 0),
        'R_NRST': (.05, -9.44, 0),
        'U_RGB': (buf, y, 0),
        'R_RGB_OE': (buf + 3.2, y - 1.25, 180),
        'R_RGB_INPUT': (buf + 3.2, y + .1, 180),
        'C_RGB_BUF': (buf - 3.2, y - 1.05, 0),
        'R_RGB': (buf - 3.2, y + .65, 0),
        'R_RGB_OUTPUT': (buf - 3.2, y + 1.88, 180),
        'U_RGB_POWER': (power, y, 180),
        'C_RGB_IN': (power - 3.2, y + 1.00, 0),
        'R_RGB_ENABLE': (power - 3.2, y - 1.00, 0),
        'C_RGB_CT': (power, y - 2.35, 0),
        'C_RGB_BULK': (power + 3.2, y + 1.21, 180),
        'R_RGB_QOD': (power + 3.2, y - .22, 180),
    }, round(limit, 6)


def prepare(cfg):
    poses, right = placement(cfg)
    parts = {q['ref']: q for q in cfg['parts']}
    for ref, (x, y, a) in poses.items():
        parts[ref].update(pcb=[round(x, 6), round(y, 6)], rotation=a, side='B.Cu')
    spec = cfg['spine_plan']
    spec['bottom_smt'] = True
    cfg['controller_bounds'] = [-9.2, -10.1, right, 12]
    cfg['rgb_routing']['driver_position_mm'] = [
        round(a + b, 6) for a, b in zip(spec['center'], parts['R_RGB']['pcb'])
    ]


def retry_interrupted(board, router, route):
    """Give only time-limited support searches a second chance on existing copper."""
    interrupted = {
        attempt['net'] for attempt in router.graph_diagnostic['attempts']
        if not attempt['connected'] and any(
            step.get('search', {}).get('reason') in ('search_budget', 'validation_budget')
            for step in attempt['searches']
        )
    }
    if not interrupted or router.expired():
        return 0
    # Keep the global deadline, expansion limit, grid and all accepted routes.
    # Recompute components so that incidental joins need no further search.
    connection, search = router.connection_budget_s, router.search_budget_s
    try:
        router.connection_budget_s = 2 * connection
        router.search_budget_s = 2 * search
        return route(board, router, interrupted, refresh_components=True)
    finally:
        router.connection_budget_s, router.search_budget_s = connection, search
