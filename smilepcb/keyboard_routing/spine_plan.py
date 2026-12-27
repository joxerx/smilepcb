"""Plan regular switch fields in mm before committing any GPIO bindings."""
from copy import deepcopy
from statistics import median

# STM32F072CBT6, back side, USB facing the bottom edge. Bank order follows
# physical pads, including the break at BOOT0 between PB7 and PB8.
LEFT = ('B3', 'B4', 'B5', 'B6', 'B7', 'B8', 'B9')
RIGHT = ('A3', 'A4', 'A5', 'A6', 'A7', 'B0', 'B1', 'B2', 'B10', 'B11')
AUX = ('A0', 'A1', 'B14', 'B13', 'B12')
NORTH = ('F0', 'C15', 'C14', 'C13')
PITCH = 19.05
MX_PAD = -3.81
LANE = .41
TAP = .95


class SpineUnavailable(ValueError):
    """Expected geometry or routing rejection. Do not use for tool failures."""


class NoControllerBay(SpineUnavailable):
    """An otherwise regular field lacks an open last-row seat."""


def match(targets, positions):
    """Minimum squared displacement, with no lane inversion or reuse."""
    scores = [(0, ())] + [None] * len(targets)
    for i, x in enumerate(positions):
        for j in range(min(i+1, len(targets)), 0, -1):
            if scores[j-1] is None:
                continue
            cost, path = scores[j-1]
            trial = cost + (x-targets[j-1])**2, path+(i,)
            if scores[j] is None or trial < scores[j]:
                scores[j] = trial
    if scores[-1] is None:
        raise SpineUnavailable('Insufficient independent column lanes')
    return scores[-1][1]


def bank_offset(index):
    """Distance from the controller to a vertical column feeder, in mm."""
    return 6.35 + .42 * index


def span(width):
    # MX stabilizer offsets measured from the stem.
    return {3:19.05, 6.25:50.0}.get(width, 11.9 if width >= 2 else 0)


def plan(layout):
    if not layout['rgb'] or not 3 <= layout['rows'] <= len(NORTH)+2:
        raise SpineUnavailable('Paired spines require RGB and 3 to 6 horizontal ranks')
    obj = deepcopy(layout)
    rows = [[] for _ in range(obj['rows'])]
    for key in obj['keys']:
        if key.get('angle_deg') or key['size_u'][1] not in (1, 2):
            raise SpineUnavailable('Paired spines require horizontal rows of axis-aligned keys')
        rows[key['matrix'][0]].append(key)
    levels = []
    for line in rows:
        line.sort(key=lambda k:k['center_mm'][0])
        rank = {round(k['center_mm'][1]-(k['size_u'][1]-1)*PITCH/2, 6) for k in line}
        if len(rank) != 1:
            raise SpineUnavailable('Cannot identify a straight rank')
        levels.append(rank.pop())
    if any(abs(b-a-PITCH) > 1e-5 for a,b in zip(levels,levels[1:])):
        raise SpineUnavailable('Expected MX row spacing')
    reference = max(rows[:-1], key=len)
    reference_index = rows.index(reference)
    count = len(reference)
    if count != obj['cols']:
        raise SpineUnavailable('At least one field rank must expose every column')
    def coord(k):
        return k['center_mm'][0]
    # The stagger is measured from the first uninterrupted unit keys.
    def first(line):
        return next((coord(k) for k in line[1:] if k['size_u'][0] == 1), coord(line[0]))
    origins = [coord(k) for k in reference]
    boundary = next((j for j in range(1, count) if origins[j]-origins[j-1] > PITCH*1.55), None)
    stations = [None]*count
    for r,line in enumerate(rows[:-1]):
        shift = first(line)-first(reference) if r >= reference_index else 0
        shift = min(PITCH, max(-PITCH, shift))
        nominal = [x+(shift if k['size_u'][0]<2 else 0) for x,k in zip(origins,reference)]
        # The outer keys stay on their respective edges.
        # A separate cluster aligned with the longest row does not inherit
        # the alphanumeric stagger. Infer its boundary from the X pitch.
        if boundary is not None:
            nominal[boundary:] = origins[boundary:]
            last = max((k for k in line if coord(k)<origins[boundary]-PITCH*.75),
                       key=coord, default=None)
            if last and last['size_u'][0]>=2:
                nominal[boundary-1] = coord(last)
        nominal[0] = coord(line[0])
        nominal[-1] = max(nominal[-1], coord(line[-1]))
        for k,c in zip(line,match([coord(k) for k in line],nominal)):
            k['matrix'] = [r,c]
            stations[c] = coord(k) + MX_PAD
    walls = []
    for key in rows[-1]:
        x = coord(key)
        walls.append((x-7.3,x+7.3))
        half = span(key['size_u'][0])
        if half:
            walls.extend((x+s*half-2.25,x+s*half+2.25) for s in (-1,1))
    # Fit the controller cell and the alternating via landings in the bay.
    windows = []
    for (_,a),(b,_) in zip(sorted(walls),sorted(walls)[1:]):
        if b-a < 18.4:
            continue
        for split in range(max(2,count-max(len(RIGHT),8+len(AUX))-1),min(len(LEFT),count-3)+1):
            aim = stations[split]+1.65
            x = max(a+9.2, min(b-9.2, aim))
            west, east = split, count-split-1
            reach = min(x-stations[split-1], stations[split+1]-x)
            if reach < 14 or abs(x-aim)>6:
                continue
            score = (abs(x-median(origins))+.5*abs(x-aim),abs(west-east),-reach)
            windows.append((score,split,x))
    if not windows:
        raise NoControllerBay('No central bay fits the controller and both banks')
    _, mid, x = min(windows)
    y = levels[-1]-1.575
    banks = []
    east = count-mid-1
    direct = min(len(RIGHT),east)
    if east > len(RIGHT):
        # A stabilizer in the landing corridor limits the innermost face.
        direct = max(east-len(AUX),8)
    # Keep the extra lanes on the foil that passes under the main via bank.
    pitch = min(LANE, (12.04 - 7.295 - .32)/(east-1)) if east>len(RIGHT) else LANE
    for sign, indexes in [(-1,range(mid-1,-1,-1)), (1,range(mid+1,count))]:
        for lane,c in enumerate(indexes):
            aux = sign>0 and lane>=direct
            landing = 7.4 if aux else (15.15+TAP*lane)
            if not aux and sign>0 and east>direct and lane:
                # Reserve a shared turn ahead of the first stabilizer.
                landing += min(7.5,max(0,stations[c]-x-landing-2))
            banks.append(dict(column=c,side=sign,index=lane,aux=aux,
                y=levels[-2]+7.295+(pitch if sign>0 else LANE)*lane+(.32 if aux else 0),
                via_x=x+sign*landing))
    bottom = match([coord(k)+MX_PAD for k in rows[-1]],stations)
    for k,c in zip(rows[-1],bottom):
        k['matrix']=[len(rows)-1,c]
    neighbors=[]
    for line in rows[:-1]:
        neighbors.append(min(line,key=lambda k:abs(coord(k)-(stations[mid]-PITCH+abs(MX_PAD)))))
    taps = [next(k for k in line if k['matrix'][1]==mid-1)['id']
            if any(k['matrix'][1]==mid-1 for k in line) else q['id']
            for line,q in zip(rows[:-1],neighbors)]
    chain = [k['id'] for i,line in enumerate(reversed(rows))
             for k in (line[::-1] if i%2 else line)]
    # Only now bind physical pins, in the order in which the branches peel.
    north = ('F1', *NORTH) if len(rows)-1 > len(NORTH) else NORTH
    obj['gpio'] = dict(cols=[*LEFT[:mid],'A2',*(RIGHT[:direct]+AUX[:east-direct])],
                       rows=[*north[:len(rows)-1],'A15'],
                       rgb_data='A10',rgb_output_enable='A9',rgb_enable='A8')
    obj['rgb_order'] = chain
    return obj, dict(center=[round(x,6),round(y,6)],middle=mid,
                     rows=[[k['id'] for k in q] for q in rows],
                     banks=banks,taps=taps, pitch=LANE,east_pitch=pitch)


def fit_parallel_lanes(origin, pitch, minimum_pitch, bounds):
    """Fit ordered lanes into per-lane Y intervals, preserving the widest pitch.

    For each pair i < j the upper bound of j and lower bound of i give
    a maximum separation. The opposite two bounds give a minimum. Once
    the step is fixed, choose the translation closest to the old origin.
    """
    if not bounds:
        return origin, pitch
    low, high = minimum_pitch, pitch
    for j, (floor, ceiling) in enumerate(bounds):
        if floor > ceiling:
            raise SpineUnavailable('Blocked lane in controller bank')
        for i, (a, b) in enumerate(bounds[:j]):
            high = min(high, (ceiling-a)/(j-i))
            low = max(low, (floor-b)/(j-i))
    if low > high + 1e-9:
        raise SpineUnavailable('Insufficient clearance for parallel controller lanes')
    start = max(a-i*high for i, (a, _) in enumerate(bounds))
    stop = min(b-i*high for i, (_, b) in enumerate(bounds))
    return min(max(origin, start), stop), high


def led_floor(limits, left, right, radius, *, front=False):
    """Minimum centreline Y below LED edges, including clearance and margin.

    Limits use the bottom of each feature plus the applicable board rule.
    Reverse LED lands only obstruct the back, apertures obstruct both layers.
    """
    return max((edge + radius + .025 for x0, x1, edge, cut in limits
                if (cut or not front) and left-radius < x1 and right+radius > x0),
               default=-float('inf'))
