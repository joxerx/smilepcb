"""Optional scan assignment for the staggered outer edge of a tilted bank."""

from collections import defaultdict

from ..key_pose import turn
from ..keyboard_routing.spine_plan import PITCH


def align_edges(keys, pairs, center):
    """Move displaced outer keys as one column, keeping all inner keys fixed.

    Find proposals against the original rows simultaneously. A move can free
    the slot needed by the next key, and no two keys may share a scan address.
    """
    banks = defaultdict(lambda: defaultdict(list))
    for index, (key, (row, _)) in enumerate(zip(keys, pairs)):
        banks[key['center_mm'][0] > center][row].append(index)
    result = list(pairs)
    for bank in banks.values():
        def distance(i):
            return abs(keys[i]['center_mm'][0] - center)

        def offset(i, j):
            a, b = keys[i], keys[j]
            if abs((a['angle_deg'] - b['angle_deg'] + 180) % 360 - 180) > 1e-6:
                return float('inf'), float('inf')
            x, y = turn(*(p - q for p, q in zip(a['center_mm'], b['center_mm'])),
                        -a['angle_deg'])
            return abs(y), abs(x)

        moves = {}
        for row, line in bank.items():
            if len(line) < 2:
                continue
            neighbor, i = sorted(line, key=distance)[-2:]
            if offset(i, neighbor)[0] < .45 * PITCH:
                continue
            # Compare the nearest inward key of each other row in local axes.
            choices = []
            for target, other in bank.items():
                if target == row:
                    continue
                inside = [j for j in other if distance(j) < distance(i)
                          and .95 * PITCH <= offset(i, j)[1] <= 2.75 * PITCH]
                if not inside:
                    continue
                j = max(inside, key=distance)
                dy, dx = offset(i, j)
                if dy < .38 * PITCH:
                    choices.append((dy, dx, target))
            if choices:
                moves[i] = min(choices)[2]
        if not moves:
            continue
        if len(set(moves.values())) != len(moves):
            raise ValueError('Ambiguous physical rows at the outer edge')
        fixed = {pair for j, pair in enumerate(result) if j not in moves}
        # Pick one common output beyond the existing outermost switch.
        # Detect the column direction from the interior of this bank.
        slopes = []
        for line in bank.values():
            inner = sorted((j for j in line if j not in moves), key=distance)
            if len(inner) >= 2:
                slopes.append(pairs[inner[-1]][1] - pairs[inner[0]][1])
        sign = 1 if sum(slopes) >= 0 else -1
        outer = [col for r, col in fixed if r in moves.values()]
        columns = [c for c in range(8) if all((c - n) * sign > 0 for n in outer)]
        if not columns:
            raise ValueError('Physical rows need a free outer column within the eight-column limit')
        column = min(columns, key=lambda c: (sum(abs(c - pairs[i][1]) for i in moves), c))
        for i, row in moves.items():
            result[i] = (row, column)
    if len(set(result)) != len(keys) or {r for r, _ in result} != {r for r, _ in pairs}:
        raise ValueError('Physical rows would lose a scan address')
    return result
