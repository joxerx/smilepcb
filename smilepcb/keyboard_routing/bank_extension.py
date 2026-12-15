"""Propose joint exits from one physical pin bank into open space in the key field."""
import math
import time
from itertools import groupby
from statistics import median


def lane(a, sign, turn, shift, end, skew):
    """Parallel offsets of a shared horizontal, 45 degree, horizontal polyline."""
    if not shift:
        return [a, (end, a[1])]
    x = turn + sign * skew
    y = a[1] + shift
    return [a, (x, a[1]), (x + sign * abs(shift), y), (end, y)]


def candidates(starts, sign, center, reach, step, clear, *, deadline):
    """Keep contiguous subgroups when a hole cuts off an outside pin.

    Positions are absolute integer nanometres. A common elbow advances each
    neighbouring bend by pitch*tan(22.5 deg) to maintain the normal pitch.
    """
    base = starts[0][1]
    elbow_offset = [round((a[1]-base)*(math.sqrt(2)-1)) for a in starts]
    near = max(abs(a[0]-center) for a in starts) + 3*step
    end = center + sign * reach
    best = None
    for rise in range(0, min(reach//2, 20*step)+1, step):
        for dy in ([-rise,rise] if rise else [0]):
            if time.monotonic() >= deadline:
                return best
            # Prove the common final straight first. These negative results
            # do not depend on where the bend starts.
            active = [i for i,a in enumerate(starts)
                      if clear(i,(end-sign*step*3,a[1]+dy),(end+sign*step,a[1]+dy))]
            if len(active) < 3 or (best and len(active) <= len(best)):continue
            for u in range(min(reach-rise-step*4,34*step),near-1,-step//2):
                if time.monotonic() >= deadline:
                    return best
                trial = {}
                for i in active:
                    path = lane(starts[i],sign,center+sign*u,dy,end,
                                (1 if dy<0 else -1)*elbow_offset[i])
                    if ((path[1][0]-path[0][0])*sign<step*2 or
                        (path[-1][0]-path[-2][0])*sign<step*3):continue
                    if all(clear(i,a,b) for a,b in reversed(list(zip(path,path[1:])))):
                        trial[i]=path
                for _,indices in groupby(enumerate(trial),lambda pair:pair[1]-pair[0]):
                    run={i:trial[i] for _,i in indices}
                    if len(run)>=3 and (not best or len(run)>len(best)):best=run
                if best and len(best)==len(starts):return best
                if not dy or (best and len(best)>=len(active)):break
    return best


def plan_banks(world, groups, rails, board, deadline):
    from smilepcb.native_worker import p
    from .local_router import vec,xy
    banks={}
    for owner,g in groups.items():
        ref,axis,sign=g['bank'];pad=g['anchor']
        if axis==0 and pad.GetNumber() in rails:
            banks.setdefault((ref,sign),[]).append((owner,pad,xy(pad.GetPosition())))
    targets={}
    controllers={b[0] for b in banks}
    for fp in board.GetFootprints():
        if fp.GetReference() in controllers:continue
        for pad in fp.Pads():
            if pad.GetNetname():targets.setdefault(pad.GetNetname(),[]).append(pad.GetPosition().x)
    proposals={}
    # A difficult first side cannot consume the entire planning window.
    # Return unused time to the following bank.
    ordered = [(k, v) for k,v in sorted(banks.items()) if len(v) >= 3]
    for index, ((_,sign),rows) in enumerate(ordered):
        now = time.monotonic()
        if now >= deadline:
            break
        until = now + (deadline-now)/(len(ordered)-index)
        rows.sort(key=lambda r:r[2][1])
        centers=[r[2] for r in rows]
        ctrl=rows[0][1].GetParentFootprint()
        cx=ctrl.GetPosition().x;face=ctrl.GetLayer()
        step=min(b[1]-a[1] for a,b in zip(centers,centers[1:]))
        if step<=0:continue
        distances=[int((median(targets.get(pad.GetNetname()) or [cx])-cx)*sign)
                   for _,pad,_ in rows]
        span=max(abs(rails[q.GetNumber()]-cx) for _,q,_ in rows)
        # A nearby column can peel early. Do not discard the entire
        # opposing window just because its third target lies inside span.
        if sorted(distances)[-3] <= 0:
            continue
        memo={}
        def clear(i,a,z):
            if distances[i] < reach:
                return False
            if reach >= floor and (z[0]-cx)*sign>reach and distances[i]>2*span:
                # The first branch must not leave the remaining bank facing
                # a socket at the very next step.
                z=(cx+sign*max(reach+step,2*span+step),z[1])
            key=reach,i,a,z
            if key not in memo:
                net=rows[i][1].GetNetname()
                memo[key]=world.clear(p.SHAPE_SEGMENT(vec(a),vec(z),world.track_width),face,net)
            return memo[key]
        # Stop just inside a branch point instead of forcing a nearby
        # switch to backtrack. A farther destination is still free to peel later.
        limit=min(sorted(distances)[-3]-step,5*span//2)
        floor=max(span+4*step,3*span//2)
        selected={}
        for reach in sorted({limit,2*span,floor,*(x-step for x in distances)},reverse=True):
            if not floor<=reach<=limit:continue
            paths=candidates(centers,sign,cx,reach,step,clear,deadline=until)
            if paths and len(paths)>len(selected):selected=paths
            if len(selected)>=sum(x>=floor for x in distances) or time.monotonic()>=until:break
        if not selected:
            # Even with no long straight available, try a common shoulder
            # before the first branch. Never shorten a discovered long bank.
            for reach in (span+2*step, span):
                if time.monotonic() >= until or reach <= max(abs(a[0]-cx) for a in centers):
                    break
                paths = candidates(centers,sign,cx,reach,step,clear,deadline=until)
                if paths:
                    selected = paths
                    break
        proposals.update({rows[i][0]:path for i,path in selected.items()})
    return proposals
