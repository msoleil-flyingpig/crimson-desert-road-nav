"""Road network of the installed game, read in place, plus routing.

Nothing is copied or shipped: the road file sits uncompressed at the start of
0008/1.paz in the player's own game folder. roadfile.py reads the format.
"""
import collections
import heapq
import math
import os

import roadfile
from i18n import Msg

MAX_BYTES = 16 * 1024 * 1024
CELL = 128.0
OFF_ROAD = 4.0          # open ground counts this many times its length
WATER = 20.0            # and water this many times more on top
GUARD = 9.0             # a guarded area counts this many times more on top
LOOK = 20.0             # directions at a junction are taken over this distance
TURN = 35               # degrees; less than this is not a turn
MERGE = 20.0            # junctions closer than this are one decision
GAP = 200.0             # longest gap between roads that a route may cross
FAR_GAP = 600.0         # the same for a group of roads that is cut off from all others


class RoadError(Exception):
    def __init__(self, text, **values):
        self.msg = Msg(text, **values)
        super().__init__(str(self.msg))


class Roads:
    def __init__(self, points, chains, wet=None, guarded=None):
        """wet(a, b) and guarded(a, b): units of water, and of guarded ground, on the
        straight line between two (x, z) spots. Set avoid to False to ignore guards."""
        self.guarded, self.avoid = guarded, True
        self.wet = wet or (lambda a, b: 0.0)
        self.pts, self.chains, self.levels = points, chains, {}
        self.edges = edges = [(a, b) for c in chains for a, b in zip(c, c[1:]) if a != b]
        self.adj = [[] for _ in points]
        self.cells = collections.defaultdict(list)
        for i, (a, b) in enumerate(edges):
            w = math.dist(points[a], points[b])
            self.adj[a].append((b, w))
            self.adj[b].append((a, w))
            (x1, _, z1), (x2, _, z2) = points[a], points[b]
            for cx in range(int(min(x1, x2) // CELL), int(max(x1, x2) // CELL) + 1):
                for cz in range(int(min(z1, z2) // CELL), int(max(z1, z2) // CELL) + 1):
                    self.cells[cx, cz].append(i)
        self.hops = self._bridge()
        self._join()
        self.extra = {}                             # what guards add to a link between two nodes
        for i, links in enumerate(self.adj if guarded else ()):
            for j, _ in links + self.hops[i]:
                if i < j and (units := guarded((points[i][0], points[i][2]), (points[j][0], points[j][2]))):
                    self.extra[i, j] = self.extra[j, i] = GUARD * units
        self.trails = self._trails()
        self.junctions = {(points[i][0], points[i][2]): i
                          for i, links in enumerate(self.adj) if len({n for n, _ in links}) > 2}

    @classmethod
    def load(cls, game_dir, wet=None, guarded=None):
        try:
            with open(os.path.join(game_dir, "0008", "1.paz"), "rb") as f:
                data = f.read(MAX_BYTES)
        except OSError:
            raise RoadError("The game's road file could not be read")
        try:
            _, points, chains = roadfile.read_roads(data)
        except roadfile.UnsupportedVersion as e:
            raise RoadError("Road data version {version} is not supported", version=e.version) from e
        except roadfile.BadRoadData as e:
            raise RoadError("The game's road data has an unexpected format") from e
        return cls(points, chains, wet, guarded)

    def lines(self, x, z, radius, detail):
        """Road polylines touching the square around (x, z), thinned to detail."""
        if detail not in self.levels:
            thin = [_thin(t, detail) for t in self.trails]
            self.levels[detail] = [(p[k:k + 33], *_box(p[k:k + 33])) for p in thin for k in range(0, len(p) - 1, 32)]
        return [p for p, x0, x1, z0, z1 in self.levels[detail]
                if x0 < x + radius and x1 > x - radius and z0 < z + radius and z1 > z - radius]

    def near(self, x, z, radius):
        """Indices of edges whose cells touch the square around (x, z)."""
        out = set()
        for cx in range(int((x - radius) // CELL), int((x + radius) // CELL) + 1):
            for cz in range(int((z - radius) // CELL), int((z + radius) // CELL) + 1):
                out.update(self.cells.get((cx, cz), ()))
        return out

    def open_ground(self, a, b):
        """Cost of going straight from a to b without a road."""
        return OFF_ROAD * math.dist(a, b) + WATER * self.wet(a, b)

    def risk(self, a, b):
        """What guards add to the way between two (x, z) spots."""
        return GUARD * self.guarded(a, b) if self.guarded and self.avoid else 0.0

    def spots(self, x, z):
        """Road spots a walker at (x, z) could head for: [(distance, edge, point)]."""
        radius = 400
        while radius <= 6400:
            out = []
            for i in self.near(x, z, radius):
                a, b = self.edges[i]
                d, p = project(x, z, self.pts[a], self.pts[b])
                if d <= radius:
                    out.append((d, i, p))
            if out:
                return sorted(out)[:60]
            radius *= 2
        return []

    def _trails(self):
        """All edges, joined across junctions to few long lines: much faster to draw."""
        links = [{n for n, _ in near} for near in self.adj]
        out = []
        for want_end in (True, False):              # start at ends first, then in loops
            for start, near in enumerate(links):
                while near and (len(near) % 2 or not want_end):
                    trail, at = [start], start
                    while links[at]:                # every step uses up one edge
                        ahead = links[at].pop()
                        links[ahead].discard(at)
                        trail.append(ahead)
                        at = ahead
                    out.append([(self.pts[i][0], self.pts[i][2]) for i in trail])
        return out

    def _bridge(self):
        """Link dead ends to nearby road nodes, so short gaps can be crossed."""
        cells = collections.defaultdict(list)
        for i, links in enumerate(self.adj):
            if links:
                cells[self.pts[i][0] // GAP, self.pts[i][2] // GAP].append(i)
        hops = [[] for _ in self.pts]
        for i in [i for i, links in enumerate(self.adj) if len(links) == 1]:
            x, y, z = self.pts[i]
            near = []
            for cx in (-1, 0, 1):
                for cz in (-1, 0, 1):
                    for j in cells.get((x // GAP + cx, z // GAP + cz), ()):
                        px, py, pz = self.pts[j]
                        d = math.hypot(px - x, pz - z)
                        if j != i and d <= GAP and abs(py - y) <= d:     # not a cliff
                            near.append((d, j))
            taken = []
            for d, j in sorted(near):               # a few spots, spread out
                if len(taken) == 4:
                    break
                if all(math.dist(self.pts[j], self.pts[k]) > GAP / 4 for k in taken):
                    taken.append(j)
                    cost = self.open_ground((x, z), (self.pts[j][0], self.pts[j][2]))
                    hops[i].append((j, cost))
                    hops[j].append((i, cost))
        return hops

    def _join(self):
        """Link groups of roads that are still cut off to the nearest larger group."""
        group, groups = {}, []
        for i, links in enumerate(self.adj):
            if links and i not in group:
                group[i], todo, members = len(groups), [i], []
                while todo:                         # every node enters once
                    n = todo.pop()
                    members.append(n)
                    for m, _ in self.adj[n] + self.hops[n]:
                        if m not in group:
                            group[m] = len(groups)
                            todo.append(m)
                groups.append(members)
        groups.sort(key=len, reverse=True)
        cells = collections.defaultdict(list)
        for k, members in enumerate(groups):
            best = None
            for i in members if k else ():
                x, y, z = self.pts[i]
                for cx in (-1, 0, 1):
                    for cz in (-1, 0, 1):
                        for j in cells.get((x // FAR_GAP + cx, z // FAR_GAP + cz), ()):
                            px, py, pz = self.pts[j]
                            d = math.hypot(px - x, pz - z)
                            if d <= FAR_GAP and abs(py - y) <= d and (best is None or d < best[0]):
                                best = d, i, j
            if best:
                _, i, j = best
                cost = self.open_ground((self.pts[i][0], self.pts[i][2]), (self.pts[j][0], self.pts[j][2]))
                self.hops[i].append((j, cost))
                self.hops[j].append((i, cost))
            for i in members:
                cells[self.pts[i][0] // FAR_GAP, self.pts[i][2] // FAR_GAP].append(i)

    def route(self, start, goal):
        """Cheapest path between two (x, z) spots as [(x, z, off_road), ...].

        off_road tells whether the leg leading to that point crosses open
        ground, which costs open_ground(). Guarded areas cost more. A two-point result is a
        straight line with no road at all.
        """
        flat = lambda i: (self.pts[i][0], self.pts[i][2])
        walk = lambda a, b: self.open_ground(a, b) + self.risk(a, b)
        ride = lambda a, b: math.dist(a, b) + self.risk(a, b)
        extra = self.extra if self.avoid else {}
        best = walk(start, goal)
        tail = [(*start, False), (*goal, True)]
        s_spots = [(walk(start, p), i, p) for _, i, p in self.spots(*start)]
        g_spots = [(walk(p, goal), i, p) for _, i, p in self.spots(*goal)]
        on_edge = {i: (d, p) for d, i, p in g_spots}
        dist, origin, ends = {}, {}, {}
        for d, i, p in s_spots:
            if i in on_edge:
                cost = d + on_edge[i][0] + ride(p, on_edge[i][1])
                if cost < best:
                    best = cost
                    tail = [(*start, False), (*p, True), (*on_edge[i][1], False), (*goal, True)]
            for n in self.edges[i]:
                cost = d + ride(p, flat(n))
                if cost < dist.get(n, math.inf):
                    dist[n], origin[n] = cost, p
        for d, i, p in g_spots:
            for n in self.edges[i]:
                cost = d + ride(p, flat(n))
                if cost < ends.get(n, (math.inf,))[0]:
                    ends[n] = (cost, p)
        heap = [(c + math.dist(flat(n), goal), n) for n, c in dist.items()]
        heapq.heapify(heap)
        prev, done, last = {}, set(), None
        while heap and heap[0][0] < best:           # each node is settled once
            n = heapq.heappop(heap)[1]
            if n in done:
                continue
            done.add(n)
            if n in ends and dist[n] + ends[n][0] < best:
                best, last = dist[n] + ends[n][0], n
            for off, links in ((False, self.adj[n]), (True, self.hops[n])):
                for m, w in links:
                    w += extra.get((n, m), 0.0)
                    if m not in done and dist[n] + w < dist.get(m, math.inf):
                        dist[m], prev[m] = dist[n] + w, (n, off)
                        origin.pop(m, None)
                        heapq.heappush(heap, (dist[m] + math.dist(flat(m), goal), m))
        if last is None:
            return tail
        legs, n = [], last
        while n not in origin:
            legs.append((*flat(n), prev[n][1]))
            n = prev[n][0]
        return ([(*start, False), (*origin[n], True), (*flat(n), False)] + legs[::-1]
                + [(*ends[last][1], False), (*goal, True)])


    def _branches(self, node):
        """Bearings of all roads leaving a junction."""
        out = []
        for first in {n for n, _ in self.adj[node]}:
            before, at, gone = node, first, math.dist(self.pts[node], self.pts[first])
            while gone < LOOK and len(self.adj[at]) == 2:
                ahead = next((n for n, _ in self.adj[at] if n != before), None)
                if ahead is None:
                    break
                before, at, gone = at, ahead, gone + max(1, math.dist(self.pts[at], self.pts[ahead]))
            out.append(bearing(self.pts[node][::2], self.pts[at][::2]))
        return out

    def turns(self, path):
        """Decisions along a route as [(distance left there, angle, keep)].

        Positive angles go right. keep marks a fork where the route runs nearly
        straight on; there the sign is the side to take. Junctions where straight
        on is the obvious way, and bends without a junction, are left out. Junctions
        close together count as one decision.
        """
        left, out = length(path), []
        for i in range(1, len(path) - 1):
            left -= math.dist(path[i - 1][:2], path[i][:2])
            node = self.junctions.get(path[i][:2])
            off_in, off_out = path[i][2], path[i + 1][2]
            crossing = off_in != off_out and LOOK <= (
                math.dist(path[i - 1][:2], path[i][:2]) if off_in else math.dist(path[i][:2], path[i + 1][:2]))
            if not crossing and (node is None or off_in or off_out):
                continue
            back, ahead = _reach(path, i, -1), _reach(path, i, 1)
            if back is None or ahead is None:
                continue
            straight = back + 180
            angle = wrap(ahead - straight)
            if abs(angle) >= TURN:
                out.append((left, i, angle, False))
            elif not crossing:
                rivals = [wrap(b - straight) for b in self._branches(node)
                          if abs(wrap(b - ahead)) > 8 and abs(wrap(b - back)) > 8]
                rivals = [r for r in rivals if abs(r) < min(TURN + 10, abs(angle) + 15)]
                if rivals:
                    nearest = min(rivals, key=lambda r: abs(r - angle))
                    out.append((left, i, 25 if angle > nearest else -25, True))
        groups = []
        for turn in out:
            if groups and groups[-1][0][0] - turn[0] < MERGE:
                groups[-1].append(turn)
            else:
                groups.append([turn])
        return [self._merge(path, g) for g in groups]

    @staticmethod
    def _merge(path, group):
        left, first, angle, keep = group[0]
        if len(group) > 1:                          # judge from before the first to behind the last
            net = wrap(_reach(path, group[-1][1], 1) - _reach(path, first, -1) - 180)
            keep = abs(net) < TURN
            angle = math.copysign(25, angle) if keep else net
        return left, angle, keep


def wrap(degrees):
    return (degrees + 180) % 360 - 180


def bearing(a, b):
    """Compass direction from a to b, both (x, z): 0 is +z, 90 is +x."""
    return math.degrees(math.atan2(b[0] - a[0], b[1] - a[1]))


def _reach(path, i, step):
    """Direction from path[i] to the spot LOOK further along (step 1) or back (-1)."""
    here, gone, j = path[i][:2], 0.0, i
    while gone < LOOK and 0 <= j + step < len(path):
        gone += math.dist(path[j][:2], path[j + step][:2])
        j += step
    return bearing(here, path[j][:2]) if path[j][:2] != here else None


def _thin(pts, gap):
    """Drop points closer than gap to the last kept one."""
    out = [pts[0]]
    for p in pts[1:-1]:
        if abs(p[0] - out[-1][0]) + abs(p[1] - out[-1][1]) >= gap:
            out.append(p)
    out.append(pts[-1])
    return out


def _box(pts):
    """Bounding box as (x0, x1, z0, z1)."""
    xs, zs = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), max(xs), min(zs), max(zs)


def project(x, z, a, b):
    """Closest point to (x, z) on segment a-b, given as (x, y, z) points."""
    dx, dz = b[0] - a[0], b[2] - a[2]
    q = dx * dx + dz * dz
    t = 0 if q == 0 else max(0, min(1, ((x - a[0]) * dx + (z - a[2]) * dz) / q))
    p = (a[0] + t * dx, a[2] + t * dz)
    return math.hypot(x - p[0], z - p[1]), p


def length(path):
    return sum(math.dist(a[:2], b[:2]) for a, b in zip(path, path[1:]))


def progress(path, x, z):
    """Return (distance from path, distance left along it, remaining path)."""
    best = None
    for i, (a, b) in enumerate(zip(path, path[1:])):
        d, p = project(x, z, (a[0], 0, a[1]), (b[0], 0, b[1]))
        if best is None or d < best[0]:
            best = (d, i, p)
    rest = [(*best[2], False)] + path[best[1] + 1:]
    return best[0], length(rest), rest
