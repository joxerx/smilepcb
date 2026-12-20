"""Experimental lateral column corridors in board coordinates, before support packing."""
from collections import defaultdict
from statistics import median

from .core_pose_geometry import _turn


def courtyard_layers(stabilizer, layer, front):
    # Account for the native courtyard even when a front mechanical envelope
    # also needs to be projected to the board back.
    return (layer,front) if stabilizer and layer!=front else (layer,)


def connector_shortfall(center, heading, bounds, span):
    axis = int(abs(heading[1])>abs(heading[0]))
    available = (bounds[axis+2]-center[axis] if heading[axis]>0
                 else center[axis]-bounds[axis])
    return max(0,span-available)


def module_reservations(pads,count,center,layer,span,width):
    windows = module_guides(pads,count,0,span,allow_spill=True)
    obstacles=[]
    for i,(x,y) in enumerate(pads):
        if not any(l<=x<=r and t<=y<=b for l,t,r,b in windows):
            continue
        axis = int(abs(y)>abs(x))
        end=[x,y]
        end[axis]=span if end[axis]>0 else -span
        if end==[x,y]:continue
        a,b=center
        obstacles.append(dict(id=f'gpio-lane-{i}',layer=layer,nets=['reserved-gpio'],
                              path=[(x+a,y+b),(end[0]+a,end[1]+b)],width_nm=width))
    return obstacles


# Physical owners in the F072CB / AP2112K / Mini-E circuit. These references
# identify generator components. The coordinates come from the placed board.
BYPASS_PINS = {
    'C_VDDA_BULK': ('U_MCU', '9'),
    'C_IO2_BULK': ('U_MCU', '36'),
    'C_IN': ('U_REG', '1'),
    'C_OUT': ('U_REG', '5'),
    'C_RGB_BUF': ('U_RGB', '5'),
    'C_RGB_IN': ('U_RGB_POWER', '1'),
    'C_RGB_BULK': ('U_RGB_POWER', '6'),
}


def bypass_origin(ref, own, pins):
    """Align the capacitor supply pad with its actual consumer before packing."""
    target = BYPASS_PINS.get(ref)
    if target is None or target not in pins:
        return None
    rail, position = pins[target]
    if not rail.startswith('+'):
        return None
    for net, offset in own:
        if net == rail:
            return tuple(a - b for a, b in zip(position, offset)), [rail]
    return None


def supply_origin(own, contacts, fallback):
    """Prefer the nearest actual connection per rail. Multiple pads get one vote."""
    groups = defaultdict(list)
    for signal, offset in own:
        if not signal or not signal.startswith('+'):
            continue
        for net, pos in contacts:
            if signal == net:
                groups[net].append(tuple(a-b for a,b in zip(pos,offset)))
    if not groups:
        return fallback, []
    def rank(target):
        return sum((x-y)**2 for x,y in zip(target,fallback)),target
    goals = [min(group,key=rank) for group in groups.values()]
    return tuple(round(sum(coords)/len(goals)) for coords in zip(*goals)),sorted(groups)


def module_guides(pads, count, margin, span, *, allow_spill=False):
    """Reserve opposing GPIO windows while the local support parts can still move."""
    pairs = []
    for axis in (0, 1):
        banks = [[], []]
        for pad in pads:
            if abs(pad[axis]) > abs(pad[1-axis]):
                banks[pad[axis] > 0].append(pad)
        sizes = list(map(len,banks))
        if min(sizes) and (sum(sizes) >= count or (allow_spill and min(sizes) >= 3)):
            # Full coverage wins. With overflow, reserve the pair that fits
            # the most pins, leaving the two other edges for rows and spill.
            pairs.append((sum(sizes) >= count, min(sizes), sum(sizes), axis, banks))
    if not pairs:
        return []
    _, _, _, axis, banks = max(pairs)
    guides = []
    for bank, edge in zip(banks, (-span,span)):
        tangents = [p[1-axis] for p in bank]
        normal = sorted((bank[0][axis],edge))
        across = [min(tangents)-margin,max(tangents)+margin]
        x,y = (normal,across) if axis == 0 else (across,normal)
        guides.append((x[0],y[0],x[1],y[1]))
    return guides


class FieldRunways:
    def __init__(self, columns, key_pitch, pad_pitch, obstacles):
        self.columns = sorted(columns)
        self.midpoint = round(median(columns))
        self.key_pitch = key_pitch
        self.pad_pitch = pad_pitch
        self.obstacles = defaultdict(list)
        for box in obstacles:
            for row in range(box[1] // key_pitch, box[3] // key_pitch + 1):
                self.obstacles[row].append(box)

    def pair_reach(self, center, offsets):
        """Free straight length shared by both launches, measured from their pads."""
        axis = int(abs(offsets[0][1]) > abs(offsets[0][0]))
        cross = 1-axis
        sign = 1 if offsets[0][axis] > 0 else -1
        start = center[axis] + offsets[0][axis]
        low, high = sorted(center[cross] + pt[cross] for pt in offsets)
        limit = self.key_pitch//2
        y0,y1 = (sorted((start, start+sign*limit)) if axis else (low,high))
        for row in range(y0//self.key_pitch, y1//self.key_pitch+1):
            for box in self.obstacles[row]:
                if box[cross] > high or box[cross+2] < low:continue
                near,far = sorted((sign*(box[i]-start) for i in (axis,axis+2)))
                if far >= 0:limit=min(limit,max(0,near))
        return limit

    def _arm(self, center, bank, sign, count):
        x, y = center
        # Stop just short of the nearest foreign copper, cutout or obstacle.
        # Search alternative contiguous pin windows, preserving physical pin order.
        ends = []
        for _, dx, dy in bank:
            line = y + dy
            reach = self.key_pitch
            for left, top, right, bottom in self.obstacles[line // self.key_pitch]:
                if top <= line <= bottom:
                    near, far = (left-x, right-x) if sign > 0 else (x-right, x-left)
                    if far > abs(dx):
                        reach = min(reach, near)
            ends.append(max(0, reach))
        best = None
        for start in range(len(bank)-count+1):
            window = bank[start:start+count]
            lengths = ends[start:start+count]
            skips = sum(b[2]-a[2] != self.pad_pitch for a,b in zip(window, window[1:]))
            rank = (min(lengths), -skips, sum(lengths), -abs(window[0][2]+window[-1][2]))
            if best is None or rank > best[0]:
                best = rank, window
        (reach, _, _, _), window = best
        # A shared rail leaves room for the first local peel beyond its end.
        stop = max(abs(window[0][1]), min(reach-self.pad_pitch*2, self.key_pitch*2//3))
        return dict(pins=[pin for pin,_,_ in window], reach=reach, x=x+sign*stop,
                    start=x+window[0][1], top=y+window[0][2], bottom=y+window[-1][2])

    def paired_lanes(self, plan):
        """How many lanes on *each* side have destinations past the launch?"""
        if plan.get('overflow'):
            return 0  # Third-bank assignment is still unknown.
        counts = []
        for side, sign in (('W', -1), ('E', 1)):
            arm = plan['arms'][side]
            if sign * (arm['x'] - arm['start']) < self.key_pitch // 3:
                return 0
            targets = sum(sign * (x - arm['x']) >= 0 for x in self.columns)
            counts.append(min(targets, len(arm['pins'])))
        return min(counts)

    def plan(self, center, banks):
        # A long matrix may need a third edge. The two opposing windows
        # are still useful even when they cannot hold every column.
        capacity = sum(len(banks[s]) for s in ('W','E'))
        count = min(len(self.columns), capacity)
        if count < len(self.columns) and min(map(len, banks.values())) < 3:
            return None
        minimum = max(1, count-len(banks['E']))
        maximum = min(len(banks['W']), count-1)
        if minimum > maximum:
            return None
        west = sum(x < center[0] for x in self.columns)
        split = min(maximum, max(minimum, west))
        arms = {'W': self._arm(center, banks['W'], -1, split),
                'E': self._arm(center, banks['E'], 1, count-split)}
        reach = [a['reach'] for a in arms.values()]
        # Reward a usable pair first. Beyond the useful length, prefer a
        # central pose over extra space which only benefits one side.
        capped = [min(d, self.key_pitch*2//3 + self.pad_pitch*2) for d in reach]
        sufficient = self.key_pitch//2 + self.pad_pitch*2
        score = (-min(sufficient,*capped)//self.pad_pitch,
                 abs(center[0]-self.midpoint)//self.key_pitch, abs(west-split),
                 -min(capped)//self.pad_pitch, abs(center[0]-self.midpoint)//self.pad_pitch, -sum(capped))
        overflow = len(self.columns) - count
        if overflow:
            # Prefer more lateral pins on equal access, retain both sides.
            return dict(arms=arms, score=(score[0], overflow, *score[2:]),
                        overflow=overflow)
        return dict(arms=arms, score=score)


def choose_columns(plan, banks, count):
    if not plan:
        return None
    result = []
    for side, arm in plan['arms'].items():
        if not set(arm['pins']) <= set(banks.get(side, ())):
            return None
        result.extend(arm['pins'])
    if len(result) == len(set(result)) == count:
        return result
    return None


def split_overflow(plan, banks, rows, columns, uncertain, unwitnessed, facing):
    """Allocate a third edge in physical order without sharing any pin.

    The lateral arms name the actual pins reserved at placement. Remaining
    pins may have to serve both families, so do not allocate an entire edge
    to one family when doing so would strand the other. Keep each split at
    an end of an edge, preferring certified GPIOs.
    """
    from itertools import combinations
    extra = plan.get('overflow', 0)
    if not extra or extra >= columns:
        return None
    lateral = choose_columns(plan, banks, columns - extra)
    if not lateral:
        return None
    chosen = set(lateral)
    if len(chosen) != len(lateral):
        return None
    free = [(side, g) for side in ('N', 'S','W','E')
            for g in banks.get(side, ()) if g not in chosen]
    if len(free) < rows + extra:
        return None
    # The first choice of pins can be made independently of their roles.
    # A stable sort preserves the physical order among equivalent pads.
    rank = lambda pair: (pair[1] in uncertain, pair[1] in unwitnessed)
    used = {pin for _,pin in sorted(free, key=rank)[:rows+extra]}
    remaining = [(side,pin) for side,pin in free if pin in used]
    # Enumerate counts per edge, not combinations of arbitrary pin subsets.
    stripes = [(side,[pin for s,pin in remaining if s==side])
               for side in ('N','S','W','E')]
    best = None
    for cuts in combinations(range(rows+3),3):
        dividers = (-1, *cuts, rows+3)
        counts = [b-a-1 for a,b in zip(dividers,dividers[1:])]
        if any(n>len(pins) for n,(_,pins) in zip(counts,stripes)):
            continue
        row_pins, spill = [], []
        for n,(side,pins) in zip(counts,stripes):
            row_pins.extend(pins[:n])
            spill.extend(pins[n:])
        cost = (sum(pin in unwitnessed for pin in row_pins),
                sum(0<n<len(pins) for n,(_,pins) in zip(counts,stripes)),
                sum(n for n,(side,_) in zip(counts,stripes) if side!=facing),
                sum(n>0 for n in counts), tuple(counts))
        if best is None or cost < best[0]:
            best = cost, dict(rows=row_pins, cols=lateral+spill)
    return best[1] if best else None


def spare_row_banks(banks,columns,uncertain):
    """Keep contiguous column windows intact. Use certified pins beyond their ends."""
    offered = {}
    for side,pins in banks.items():
        if side in ('N','S'):
            offered[side] = list(pins)
            continue
        indices = [i for i,g in enumerate(pins) if g in columns]
        offered[side] = [g for i,g in enumerate(pins)
                         if g not in uncertain and indices and
                         (i<min(indices) or i>max(indices))]
    return offered


def runway_estimator(oracle, cfg, objects, baseline, key_pitch, track_width):
    from smilepcb.keyboard_layout import COL_PINS, ROW_PINS
    chip = next(f for f in objects if hasattr(f, 'Pads') and f.GetReference() == 'U_MCU')
    center = chip.GetPosition()
    gpio = {v:k for k,v in cfg['mcu_gpio_pads'].items() if k in set(COL_PINS + ROW_PINS)}
    pins = [(gpio[d.GetNumber()], d.GetPosition().x-center.x, d.GetPosition().y-center.y)
            for d in chip.Pads() if d.GetNumber() in gpio]
    usb = [(d.GetPosition().x-center.x,d.GetPosition().y-center.y)
           for signal in ('USB_DP','USB_DM') for d in chip.Pads() if d.GetNetname()==signal]
    pitch = min(abs(y-v) for _,x,y in pins for _,u,v in pins if x == u and y != v)
    obstacles = []
    for item in oracle.fixed:
        if item['layer'] != chip.GetLayer() or item['kind'] == 'body':
            continue
        left, top, right, bottom = item['box']
        margin = item['gap_nm'] + track_width//2
        obstacles.append((left-margin, top-margin, right+margin, bottom+margin))
    columns = defaultdict(list)
    for key in cfg['layout']['keys']:
        columns[key['matrix'][1]].append(round(key['center_mm'][0]*1e6))
    field = FieldRunways([median(xs) for xs in columns.values()], key_pitch, pitch, obstacles)
    offset = center.x-baseline['origin_nm'][0], center.y-baseline['origin_nm'][1]
    max_lateral = max(sum(abs(q[axis]) > abs(q[1-axis]) for _, *q in pins) for axis in (0,1))
    rotated = {}
    def estimate(pose):
        angle = pose['rotation_deg']-baseline['rotation_deg']
        if angle not in rotated:
            banks = {'W': [], 'E': []}
            for pin, x, y in pins:
                dx, dy = _turn((x,y), angle)
                if abs(dx) > abs(dy):
                    banks['E' if dx > 0 else 'W'].append((pin, dx, dy))
            for bank in banks.values():
                bank.sort(key=lambda item: item[2])
            rotated[angle] = banks
        location = tuple(a+b for a,b in zip(pose['origin_nm'], _turn(offset,angle)))
        # Do not let a partial pair displace an existing complete proposal
        # on layouts for which the opposite orientation already fits.
        if len(columns) <= max_lateral and sum(map(len,rotated[angle].values())) < len(columns):
            return None
        result=field.plan(location, rotated[angle])
        if result:
            pair=[_turn(p,angle) for p in usb]
            shortfall=connector_shortfall(location,pair[0],oracle.bounds,key_pitch) if pair else 0
            if cfg['layout'].get('rgb'):
                free=field.pair_reach(location,pair) if len(pair)==2 else 0
                result['usb_launch_nm']=free
                result['paired_lanes']=field.paired_lanes(result)
                capacity,*balance=result['score']
                result['score']=(shortfall//pitch,capacity,-(free//pitch),*balance)
            else:
                result['score']=(shortfall//pitch,*result['score'])
        return result
    return estimate
