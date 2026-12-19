"""Follow staggered rows with one continuous lane and one tap per pad."""
import math

from smilepcb.key_pose import turn
from .cluster_axes import LinkFrame


def plan_lane(points, angle, clear):
    """Choose one side and a sequence of mutually reachable tap heights.

    Each candidate is expressed relative to its pad. Different stagger offsets
    can cancel, yielding one straight span across several switches.
    """
    def offset(p, x, y):
        dx, dy = turn(x, y, angle)
        return p[0]+round(dx), p[1]+round(dy)

    def taps(p, sign):
        for distance in range(7_500_000, 10_500_001, 500_000):
            for shift in (0, 1_500_000, 1_000_000, 2_000_000, -1_500_000):
                tip = offset(p, shift, distance*sign)
                branch = [p, offset(p,shift,abs(shift)*sign),tip] if shift else [p,tip]
                if clear(branch):
                    yield branch
                    break

    def span(a, b):
        frame = LinkFrame(a, b, angle)
        x, y = frame.target
        if x <= abs(y):
            return
        if not y:
            yield [a,b]
            return
        run = x-abs(y)
        for lead in (run//2,run//4,3*run//4,0,run):
            path = [a]
            if lead:
                path.append(frame.native((lead,0)))
            if lead < run:
                path.append(frame.native((lead+abs(y),y)))
            yield path+[b]

    def cost(path):
        return sum(math.dist(a,b) for a,b in zip(path,path[1:])) + (len(path)-2)*1_000_000

    best = None
    for side in (-1, 1):
        frontier = [(cost(tap),tap[-1],[[tap]]) for tap in taps(points[0], side)]
        for p in points[1:]:
            if not frontier:
                break
            following = []
            for tap in taps(p, side):
                choice = None
                for score, tip, paths in frontier:
                    for lane in span(tip,tap[-1]):
                        total = score+cost(lane)+cost(tap)
                        if (choice is None or total < choice[0]) and clear(lane):
                            choice = total,tap[-1],paths+[[lane,tap]]
                            break
                if choice:
                    following.append(choice)
            frontier = following
        if frontier:
            candidate = min(frontier, key=lambda x:x[0])
            if best is None or candidate[0]<best[0]:
                best = candidate
    return best[2] if best else None


def row_plans(router, pads, cluster, layer, net, deadline):
    from itertools import groupby
    import time
    from .grid_search import valid_plan
    from .local_router import xy
    plans = {}
    if not router._candidate_source_refresh(net):
        return plans
    for group, run in groupby(enumerate(pads),lambda item:cluster(item[1])):
        members = list(run)
        if not group or not group.angle or len(members)<3:
            continue
        def clear(path):
            if time.monotonic() >= deadline:
                raise TimeoutError
            return valid_plan(router, [(layer,path)], [], net)
        try:
            candidate = plan_lane([xy(pad.GetPosition()) for _,pad in members],group.angle,clear)
        except TimeoutError:
            break
        if candidate:
            start = members[0][0]
            candidate[1] = candidate[0]+candidate[1]
            for i, paths in enumerate(candidate[1:]):
                plans[start+i] = paths
    return plans
