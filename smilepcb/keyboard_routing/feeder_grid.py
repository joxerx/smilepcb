"""Negotiate parallel matrix feeders against an immutable two-layer field.

The raster only proposes routes. Track and via congestion are priced separately
and history persists across passes. Native geometry and physical pads decide
admission of the complete batch in the caller's transaction.
"""

import collections
import heapq
import math
import time
from array import array

from smilepcb.keyboard_routing.bank_geometry import terminal_origin


def heading(origin, tip):
    dx = tip[0] - origin[0]
    dy = tip[1] - origin[1]
    if (not dx and not dy) or (dx and dy and abs(dx) != abs(dy)):
        raise ValueError("Expected an octilinear source exit")
    length = max(abs(dx), abs(dy))
    return dx // length, dy // length


def spans(a, b, r):
    # Convex hull of two discs. Enumerate the intersection with horizontal grid lines.
    x, y = a
    u, v = b
    if y > v:
        x, y, u, v = u, v, x, y
    dx = u - x
    dy = v - y
    hypot = math.hypot(dx, dy)
    if not dy:
        for j in range(math.ceil(y - r), math.floor(y + r) + 1):
            w = math.sqrt(max(0, r * r - (j - y) ** 2))
            yield j, math.ceil(min(x, u) - w), math.floor(max(x, u) + w)
        return
    offset = r * dx / hypot
    for j in range(math.ceil(y - r), math.floor(v + r) + 1):
        left, right = math.inf, -math.inf
        if abs(j - y) <= r:
            w = math.sqrt(max(0, r * r - (j - y) ** 2))
            left = x - w
            right = x + w
        if abs(j - v) <= r:
            w = math.sqrt(max(0, r * r - (j - v) ** 2))
            left = min(left, u - w)
            right = max(right, u + w)
        center = x + (j - y) * dx / dy
        if y + offset <= j <= v + offset:
            left = min(left, center - r * hypot / dy)
        if y - offset <= j <= v - offset:
            right = max(right, center + r * hypot / dy)
        if left <= right:
            yield j, math.ceil(left), math.floor(right)


def box(sh):
    b = sh.BBox()
    return b.GetLeft(), b.GetTop(), b.GetRight(), b.GetBottom()


class Scene:
    def __init__(self, u, ports, nets, step, bridge=None):
        from smilepcb.native_worker import p

        self.u = u
        self.step = step
        self.ports = {q["net"]: q for q in ports if q["net"] in nets}
        self.bridge_net = bridge["net"] if bridge else None
        routes = set(nets)
        if bridge:
            routes.add(self.bridge_net)
        self.ids = {n: i + 1 for i, n in enumerate(sorted(routes))}
        b = u.board.GetBoardEdgesBoundingBox()
        self.x0 = b.GetLeft() - 10 * step
        self.y0 = b.GetTop() - 10 * step
        self.w = math.ceil(b.GetWidth() / step) + 21
        self.h = math.ceil(b.GetHeight() / step) + 21
        self.size = self.w * self.h
        if self.size > 6000000 or min(self.w, self.h) <= 21 or len(routes) > 254:
            raise ValueError("Matrix raster exceeds the working set")
        if set(self.ports) != set(nets) or len([q for q in ports if q["net"] in nets]) != len(nets):
            raise ValueError("Need one registered controller exit per matrix net")
        self.faces = (p.F_Cu, p.B_Cu)
        self.free = bytearray(self.size * 2)
        self.no_via = bytearray(self.size)
        self.goals = bytearray(self.size * 2)
        self.anchors = collections.defaultdict(list)
        self.pressure = array("H", [0]) * (self.size * 2)
        self.history = array("H", [0]) * (self.size * 2)
        self.via_pressure = array("H", [0]) * self.size
        self.via_history = array("H", [0]) * self.size
        self.costs = array("I", [0]) * (self.size * 2)
        self.prev = array("i", [0]) * (self.size * 2)
        self.start = {}
        self.stamp_cache = {}
        self.gap = max(
            u.generation.foreign_copper_clearance_nm,
            u.minimum_clearance,
            *(u.net_clearances.get(n, 0) for n in routes),
        )
        self.wire = u.track_width // 2
        self.via = u.via_width // 2
        self.src = {i for port in ports for i in (*port["pad_ids"], *port["added_ids"])}
        if (u.via_width + self.gap) >= 9 * step or step * 0.73 >= u.track_width:
            raise ValueError("Unsupported clearance or feeder pitch")
        self.build(u, ports)
        if bridge:
            self.attach_return(bridge)
        if any(not self.anchors[i] for i in self.ids.values()):
            raise ValueError("Field anchor missing")

    def coords(self, a):
        return ((a[0] - self.x0) / self.step, (a[1] - self.y0) / self.step)

    def point(self, k):
        j, i = divmod(k % self.size, self.w)
        return (i * self.step + self.x0, j * self.step + self.y0)

    def paint(self, a, b, r, id, layer, goal=False):
        via = layer is None
        offset = 0 if via else layer * self.size
        buf = self.goals if goal else self.no_via if via else self.free
        for y, left, right in spans(self.coords(a), self.coords(b), r / self.step):
            if y < 0 or y >= self.h:
                continue
            i = offset + y * self.w + max(0, left)
            j = offset + y * self.w + min(self.w, right + 1)
            if j <= i:
                continue
            if goal or id == 255:
                buf[i:j] = bytes([id]) * (j - i)
            else:
                for k in range(i, j):
                    if buf[k] == 0:
                        buf[k] = id
                    elif buf[k] != id:
                        buf[k] = 255

    def mark(self, a, b, r, layer, id, gap, land=False):
        # Inflate by chord sagitta so a grid edge cannot cut a circular corner.
        rr = r + gap + self.wire
        self.paint(a, b, math.hypot(rr, self.step * 0.708), id, layer)
        self.paint(a, b, r + gap + self.via, 255 if land else id, None)

    def build(self, u, ports):
        from smilepcb.keyboard_routing.local_router import xy
        from smilepcb.native_worker import p

        seen = set()
        tracks = {t.m_Uuid.AsString(): t for t in u.board.GetTracks()}
        for z, face in enumerate(self.faces):
            for rows in u.buckets[face].values():
                for uid, sh, n, gap in rows:
                    if (uid, z) in seen:
                        continue
                    seen.add((uid, z))
                    net = self.ids.get(n, 255)
                    is_src = uid in self.src
                    id = 255 if is_src else net
                    gap = max(gap, self.gap)
                    if uid in tracks and isinstance(tracks[uid], p.PCB_TRACK):
                        t = tracks[uid]
                        a, b = xy(t.GetStart()), xy(t.GetEnd())
                        r = (t.GetWidth(face) if isinstance(t, p.PCB_VIA) else t.GetWidth()) / 2
                        self.mark(a, b, r, z, id, gap)
                    else:
                        # Conservative rectangle (incl. exchange margin).
                        x1, y1, x2, y2 = box(sh)
                        for via, pad in [(False, self.wire), (True, self.via)]:
                            extra = gap + pad
                            left = math.ceil((x1 - extra - self.x0) / self.step)
                            right = math.floor((x2 + extra - self.x0) / self.step)
                            top = math.ceil((y1 - extra - self.y0) / self.step)
                            bottom = math.floor((y2 + extra - self.y0) / self.step)
                            buf = self.no_via if via else self.free
                            for j in range(max(0, top), min(bottom + 1, self.h)):
                                k = (0 if via else z * self.size) + j * self.w
                                lo = k + max(left, 0)
                                hi = k + min(self.w, right + 1)
                                if hi <= lo:
                                    continue
                                if via or id == 255:
                                    buf[lo:hi] = bytes([255]) * (hi - lo)
                                else:
                                    for h in range(lo, hi):
                                        buf[h] = id if buf[h] in (0, id) else 255
                        a = b = ((x1 + x2) // 2, (y1 + y2) // 2)
                    if id != 255 and n != self.bridge_net:
                        self.paint(a, b, self.step * 0.73, id, z, goal=True)
                        self.anchors[id].extend([a, b])
        seen.clear()
        for rows in u.holes.values():
            for uid, sh, n in rows:
                if uid in seen:
                    continue
                seen.add(uid)
                x1, y1, x2, y2 = box(sh)
                r = min(x2 - x1, y2 - y1) / 2
                a = (x1 + r, y1 + r)
                b = (x2 - r, y2 - r)
                for z in range(2):
                    self.mark(a, b, r, z, self.ids.get(n, 255), u.hole_clearances[uid], True)
        for j in range(u.outline.OutlineCount()):
            for k in range(-1, u.outline.HoleCount(j)):
                chain = u.outline.Outline(j) if k < 0 else u.outline.Hole(j, k)
                pts = [xy(chain.CPoint(i)) for i in range(chain.PointCount())]
                for a, b in zip(pts, pts[1:] + pts[:1]):
                    for z in range(2):
                        self.mark(a, b, 0, z, 255, u.edge_clearance + 10000)
        for q in ports:
            a = tuple(q["exit_nm"])
            o = terminal_origin(q)
            h = heading(o, a)
            z = self.faces.index(q["exit_layer"])
            b = tuple(v + 500000 * i for v, i in zip(a, h))
            id = self.ids.get(q["net"], 255)
            self.mark(a, b, self.wire, z, id, self.gap)
        # Do not rely on an intact outline to bound neighbor or stamp indexing.
        for layer in (0, self.size):
            for row in range(self.h):
                k = layer + row * self.w
                if row < 9 or row >= self.h - 9:
                    self.free[k : k + self.w] = bytes([255]) * self.w
                else:
                    self.free[k : k + 9] = self.free[k + self.w - 9 : k + self.w] = bytes([255]) * 9
        for n, q in self.ports.items():
            self.start[self.ids[n]] = self.launch(q)

    def attach_return(self, split):
        """Project the previous failure onto the restored, real ground components.

        A connected component can offer hundreds of legitimate contacts. A
        centreline sample is an endpoint proposal, never a connectivity proof.
        """
        from .native_graph import copper_graph

        net = split["net"]
        pid = self.ids[net]
        graph = copper_graph(self.u.board, {net}, self.u.deadline, include_zones=False)
        lookup = {node["item"].m_Uuid.AsString(): graph["find"](i) for i, node in enumerate(graph["nodes"])}
        if not (set(split["island"]) | set(split["core"])) <= lookup.keys():
            raise ValueError("Ground feedback lost a physical pad")
        island = {lookup[uid] for uid in split["island"]}
        core = {lookup[uid] for uid in split["core"]}
        if not island or not core or island & core:
            raise ValueError("Stale ground feedback")
        starts = {}
        for i, node in enumerate(graph["nodes"]):
            root = graph["find"](i)
            if root not in core and root not in island:
                continue
            a, b = node["points"][0], node["points"][-1]
            for face in node["shapes"]:
                layer = self.faces.index(face)
                if root in core:
                    self.paint(a, b, self.step * 0.73, pid, layer, goal=True)
                    self.anchors[pid].extend((a, b))
                    continue
                for row, l, r in spans(self.coords(a), self.coords(b), 0.73):
                    if not 0 <= row < self.h:
                        continue
                    for col in range(max(0, l), min(self.w, r + 1)):
                        key = layer * self.size + row * self.w + col
                        if self.free[key] in (0, pid):
                            starts[key] = [self.point(key)]
        self.start[pid] = dict(sorted(starts.items()))
        self.anchors[pid].sort()

    def launch(self, q):
        from smilepcb.keyboard_routing.grid_search import valid_plan

        a = tuple(q["exit_nm"])
        o = terminal_origin(q)
        h = heading(o, a)
        z = self.faces.index(q["exit_layer"])
        id = self.ids[q["net"]]
        ans = {}
        for run in (500000, 375000, 625000, 750000, 1000000, 1250000, 1500000):
            x, y = self.coords(tuple(v + run * i for v, i in zip(a, h)))
            for dx, dy in [(0, 0), (-h[1], h[0]), (h[1], -h[0])]:
                k = z * self.size + (round(y) + dy) * self.w + round(x) + dx
                if not 0 <= k < 2 * self.size or k in ans or self.free[k] not in (0, id):
                    continue
                b = self.point(k)
                vx = b[0] - a[0]
                vy = b[1] - a[1]
                mag = min(abs(vx), abs(vy))
                sx = 1 if vx > 0 else -1
                sy = 1 if vy > 0 else -1
                mid = (b[0] - sx * mag, b[1] - sy * mag) if not all(h) else (a[0] + sx * mag, a[1] + sy * mag)
                path = [a] + ([mid] if mid not in (a, b) else []) + [b]
                if valid_plan(self.u, [(q["exit_layer"], path)], [], q["net"]):
                    ans[k] = path
            if len(ans) >= 3:
                break
        return ans


def route(s, id, multiplier, deadline):
    w = s.w
    size = s.size
    mark = s.free
    goal = s.goals
    vmark = s.no_via
    congestion = s.pressure
    history = s.history
    vcon = s.via_pressure
    vh = s.via_history
    cost = s.costs
    prev = s.prev
    starts = s.start[id]
    if not starts:
        return None
    a = s.point(next(iter(starts)))
    b = min(s.anchors[id], key=lambda pt: math.dist(a, pt))
    tx, ty = [round(v) for v in s.coords(b)]
    todo = []
    used = []
    weight = 2

    def estimate(k):
        j, i = divmod(k % size, w)
        dx = abs(i - tx)
        dy = abs(j - ty)
        return int(weight * (10 * max(dx, dy) + 4 * min(dx, dy)))

    for k, path in starts.items():
        score = (
            1
            + int(10 * math.dist(path[0], path[-1]) / s.step)
            + max(0, len(path) - 2) * 12
            + congestion[k] * multiplier
            + history[k]
        )
        todo.append((estimate(k) + score, score, k))
        used.append(k)
        cost[k] = score
        prev[k] = -1
    heapq.heapify(todo)
    dirs = [(1, 10), (-1, 10), (w, 10), (-w, 10), (w + 1, 14), (w - 1, 14), (-w - 1, 14), (-w + 1, 14)]
    via_cost = round(20000000 / s.step)
    steps = 0
    try:
        while todo:
            _, g, k = heapq.heappop(todo)
            if g != cost[k]:
                continue
            if goal[k] == id:
                path = []
                while k != -1:
                    path.append(k)
                    k = prev[k]
                return path[::-1]
            steps += 1
            if not (steps & 1023) and (time.monotonic() > deadline or steps > 240000):
                break
            before = prev[k]
            heading = k - before
            for delta, base in dirs:
                j = k + delta
                if mark[j] not in (0, id):
                    continue
                dist = g + base + (0 if heading == delta or before < 0 or abs(heading) == size else 33)
                if cost[j] and cost[j] <= dist:
                    continue
                dist += congestion[j] * multiplier + history[j]
                if not cost[j] or dist < cost[j]:
                    if not cost[j]:
                        used.append(j)
                    cost[j] = dist
                    prev[j] = k
                    heapq.heappush(todo, (dist + estimate(j), dist, j))
            v = k % size
            if vmark[v] in (0, id):
                j = k + size if k < size else k - size
                if mark[j] not in (0, id):
                    continue
                dist = g + via_cost + vcon[v] * multiplier * 3 + vh[v]
                if not cost[j] or dist < cost[j]:
                    if not cost[j]:
                        used.append(j)
                    cost[j] = dist
                    prev[j] = k
                    heapq.heappush(todo, (dist + estimate(j), dist, j))
    finally:
        for k in used:
            cost[k] = 0
    return None


def stamp(s, path):
    tracks = set()
    vias = set()
    sites = set()
    jumps = set()

    def offsets(radius):
        if radius not in s.stamp_cache:
            lim = math.ceil(radius / s.step)
            s.stamp_cache[radius] = tuple(
                y * s.w + x
                for y in range(-lim, lim + 1)
                for x in range(-lim, lim + 1)
                if (x * x + y * y) * s.step**2 < radius**2
            )
        return s.stamp_cache[radius]

    track = offsets(math.hypot(s.wire * 2 + s.gap, 0.708 * s.step))
    via = offsets(s.via + s.wire + s.gap)
    other = offsets(2 * s.via + s.gap)
    prev = None
    for k in path:
        pos = k % s.size
        if prev is not None and abs(k - prev) == s.size:
            tracks.update(pos + d for d in via)
            tracks.update(pos + d + s.size for d in via)
            vias.update(pos + d for d in other)
            jumps.add(pos)
        else:
            tracks.update(k + d for d in track)
            vias.update(pos + d for d in via)
        sites.add(k)
        prev = k
    return tracks, vias, sites, jumps


def add(s, st, sign):
    for k in st[0]:
        s.pressure[k] += sign
    for k in st[1]:
        s.via_pressure[k] += sign


def plans(s, id, path):
    layers = s.faces
    size = s.size
    legs = []
    vias = []
    chain = s.start[id][path[0]][:]
    z = path[0] // size
    for a, b in zip(path, path[1:]):  # noqa: RUF007 - embedded KiCad Python 3.9
        if abs(a - b) == size:
            if len(chain) > 1:
                legs.append((layers[z], chain))
            vias.append(s.point(a))
            chain = [s.point(b)]
            z = 1 - z
        else:
            point = s.point(b)
            if len(chain) > 1:
                x, y = chain[-2]
                u, v = chain[-1]
                if (u - x) * (point[1] - v) == (v - y) * (point[0] - u) and (u - x) * (point[0] - u) + (
                    v - y
                ) * (point[1] - v) > 0:
                    chain[-1] = point
                    continue
            chain.append(point)
    if len(chain) > 1:
        legs.append((layers[z], chain))
    return legs, vias


def negotiate(s, deadline):

    ids = sorted(s.ids.values(), key=lambda i: (len(s.start[i]), i))
    names = {i: n for n, i in s.ids.items()}
    todo = ids
    planset = {}
    stamps = {}
    for it in range(52):
        strength = min(110, 9 + it * 6)
        for id in todo:
            if time.monotonic() > deadline:
                raise TimeoutError("Negotiation deadline reached")
            if id in stamps:
                add(s, stamps[id], -1)
            path = route(s, id, strength, deadline)
            if path is None and id not in planset:
                raise ValueError("Controller exit cannot reach its field")
            if path:
                planset[id] = path
                stamps[id] = stamp(s, path)
            if id in stamps:
                add(s, stamps[id], 1)
        conflicts = {}
        for i, st in stamps.items():
            a = {k for k in st[2] if s.pressure[k] > 1}
            b = {k for k in st[3] if s.via_pressure[k] > 1}
            if a or b:
                conflicts[i] = len(a) + len(b) * 2
                for k in a:
                    s.history[k] += 30
                for k in b:
                    s.via_history[k] += 42
        if not conflicts:
            return [(names[i], *plans(s, i, path)) for i, path in planset.items()], it + 1
        todo = sorted(conflicts, key=lambda i: (-conflicts[i], (i + it) % len(ids)))
    raise ValueError("Unresolved conflicts in matrix feeder batch")
