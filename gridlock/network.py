"""Street-grid network with fixed-time signalized intersections.

The network is a rectangular grid of intersections. Every pair of adjacent
intersections is joined by two one-way links (one per travel direction), so
all streets are bidirectional. Boundary nodes act as entry points (vehicles
spawn on the inward link leaving a boundary node) and exit points (a trip
ends when the vehicle completes its final link into a boundary node).

Each intersection runs a fixed-time signal plan cycling through four phases:

    N/S green -> N/S yellow -> E/W green -> E/W yellow -> (repeat)

Vehicles may only enter an intersection during the green phase for their
axis of travel; yellow is treated conservatively (stop if you have not yet
reached the stop line).  Each intersection can carry a per-intersection
offset that shifts the whole cycle in time, which lets a city configure
green waves along a corridor.
"""

NS_GREEN = "ns_green"
NS_YELLOW = "ns_yellow"
EW_GREEN = "ew_green"
EW_YELLOW = "ew_yellow"

PHASE_ORDER = (NS_GREEN, NS_YELLOW, EW_GREEN, EW_YELLOW)

# Shortest block that still holds a short queue of 5 m cars with 2 m gaps;
# below this a link cannot even fit the entry spacing plus a stop line.
MIN_BLOCK = 30.0

# Fixed link-creation order (E, W, S, N) keeps BFS routes deterministic.
_DIRECTIONS = ((1, 0, "ew", "W"), (-1, 0, "ew", "E"), (0, 1, "ns", "N"), (0, -1, "ns", "S"))


class SignalPlan:
    """Fixed-time traffic-signal controller for one intersection."""

    def __init__(self, ns_green=25.0, ns_yellow=5.0, ew_green=25.0, ew_yellow=5.0,
                 offset=0.0):
        durations = (float(ns_green), float(ns_yellow), float(ew_green), float(ew_yellow))
        if any(d <= 0.0 for d in durations):
            raise ValueError("all signal phase durations must be positive")
        self.durations = dict(zip(PHASE_ORDER, durations))
        self.cycle_length = sum(durations)
        self.offset = float(offset) % self.cycle_length
        self._bounds = []
        acc = 0.0
        for name in PHASE_ORDER:
            acc += self.durations[name]
            self._bounds.append((acc, name))

    def phase(self, t):
        """Name of the active phase at simulation time ``t`` (seconds)."""
        u = (t + self.offset) % self.cycle_length
        for bound, name in self._bounds:
            if u < bound:
                return name
        return PHASE_ORDER[0]

    def phase_durations(self):
        """List of ``(phase_name, duration)`` in cycle order."""
        return [(name, self.durations[name]) for name in PHASE_ORDER]

    def allows(self, t, axis):
        """True when links of ``axis`` ('ns' or 'ew') have right of way at ``t``.

        Yellow is treated as a stop for vehicles that have not yet crossed
        the stop line, so only the green phase permits entry.
        """
        if axis not in ("ns", "ew"):
            raise ValueError("axis must be 'ns' or 'ew'")
        return self.phase(t) == (NS_GREEN if axis == "ns" else EW_GREEN)


class MaxPressureSignal:
    """Actuated controller choosing the green axis by max pressure.

    Max-pressure control (Varaiya 2013) gives green to the approach whose
    queued vehicles most outnumber the vehicles already on its exit
    streets.  The simulation calls ``update`` every tick with each axis's
    pressure; a green is held for at least ``min_green`` seconds and at
    most ``max_green``, and every switch passes through ``yellow``.  The
    ``phase``/``allows`` interface matches :class:`SignalPlan`, so the rest
    of the simulator does not care which controller a node runs.
    """

    def __init__(self, min_green=20.0, max_green=60.0, yellow=4.0):
        if not 0 < min_green <= max_green or yellow <= 0:
            raise ValueError("need 0 < min_green <= max_green and yellow > 0")
        self.min_green = float(min_green)
        self.max_green = float(max_green)
        self.yellow = float(yellow)
        self.current = NS_GREEN
        self.since = 0.0
        self.switches = 0

    def phase(self, t):
        return self.current

    def allows(self, t, axis):
        if axis not in ("ns", "ew"):
            raise ValueError("axis must be 'ns' or 'ew'")
        return self.current == (NS_GREEN if axis == "ns" else EW_GREEN)

    def update(self, t, ns_pressure, ew_pressure):
        held = t - self.since
        if self.current in (NS_YELLOW, EW_YELLOW):
            if held >= self.yellow:
                self.current = EW_GREEN if self.current == NS_YELLOW else NS_GREEN
                self.since = t
            return
        mine, other = ((ns_pressure, ew_pressure) if self.current == NS_GREEN
                       else (ew_pressure, ns_pressure))
        if held >= self.max_green or (held >= self.min_green and other > mine):
            self.current = NS_YELLOW if self.current == NS_GREEN else EW_YELLOW
            self.since = t
            self.switches += 1


class Node:
    """One intersection (or grid corner) of the street network."""

    __slots__ = ("nid", "i", "j", "x", "y", "links_out", "boundary", "signal")

    def __init__(self, nid, i, j, x, y):
        self.nid = nid
        self.i = i
        self.j = j
        self.x = x
        self.y = y
        self.links_out = []
        self.boundary = False
        self.signal = None


class Link:
    """One one-way travel direction of a street segment."""

    __slots__ = ("lid", "from_node", "to_node", "axis", "ux", "uy", "length",
                 "entry_side")

    def __init__(self, lid, from_node, to_node, axis, ux, uy, length, entry_side):
        self.lid = lid
        self.from_node = from_node
        self.to_node = to_node
        self.axis = axis  # 'ns' or 'ew'
        self.ux = ux
        self.uy = uy
        self.length = length
        self.entry_side = entry_side  # compass side vehicles enter from, or None


class Network:
    """A rectangular grid of intersections joined by bidirectional streets."""

    def __init__(self, cols=5, rows=5, block=120.0, margin=60.0,
                 ns_green=25.0, ns_yellow=5.0, ew_green=25.0, ew_yellow=5.0,
                 offset_step=0.0, control="fixed", min_green=20.0,
                 max_green=60.0):
        if cols < 2 or rows < 2:
            raise ValueError("grid needs at least 2x2 intersections")
        if block < MIN_BLOCK:
            raise ValueError("block must be at least %g m" % MIN_BLOCK)
        self.cols = cols
        self.rows = rows
        self.block = float(block)
        self.margin = float(margin)

        self.nodes = []
        self._node_grid = {}
        for j in range(rows):
            for i in range(cols):
                nid = len(self.nodes)
                node = Node(nid, i, j, margin + i * block, margin + j * block)
                node.boundary = (i in (0, cols - 1)) or (j in (0, rows - 1))
                self.nodes.append(node)
                self._node_grid[(i, j)] = node

        self.links = []
        self.entry_links_by_side = {"N": [], "S": [], "E": [], "W": []}
        for node in self.nodes:
            for dx, dy, axis, entry_side in _DIRECTIONS:
                nb = self._node_grid.get((node.i + dx, node.j + dy))
                if nb is None:
                    continue
                lid = len(self.links)
                link = Link(lid, node, nb, axis, float(dx), float(dy),
                            float(block), None)
                node.links_out.append(lid)
                if self._points_inward(node, dx, dy):
                    link.entry_side = entry_side
                    self.entry_links_by_side[entry_side].append(lid)
                self.links.append(link)

        # Fixed-time signal at every intersection; a per-intersection offset
        # of offset_step * (i + j) runs each node's cycle that much *ahead*
        # of its west/north neighbour.  A negative step of block / speed
        # (equivalently cycle - block / speed) therefore delays each green
        # by the travel time, a green wave for eastbound and southbound
        # traffic; a positive step favours westbound and northbound.
        self.cycle = dict(ns_green=ns_green, ns_yellow=ns_yellow,
                          ew_green=ew_green, ew_yellow=ew_yellow)
        self.offset_step = float(offset_step)
        cycle_length = sum(self.cycle.values())
        if control not in ("fixed", "maxpressure"):
            raise ValueError("control must be 'fixed' or 'maxpressure'")
        self.control = control
        for node in self.nodes:
            if control == "maxpressure":
                node.signal = MaxPressureSignal(min_green, max_green,
                                                yellow=max(ns_yellow, ew_yellow))
            else:
                node.signal = SignalPlan(offset=((node.i + node.j)
                                                 * self.offset_step)
                                         % cycle_length, **self.cycle)
        self.links_in = [[] for _ in self.nodes]
        for link in self.links:
            self.links_in[link.to_node.nid].append(link.lid)

        self.exit_nodes = [n.nid for n in self.nodes if n.boundary]
        self._route_cache = {}

    def _points_inward(self, node, dx, dy):
        """True for a link leaving a boundary node perpendicular into the grid."""
        if not node.boundary:
            return False
        return ((node.i == 0 and dx == 1) or (node.i == self.cols - 1 and dx == -1)
                or (node.j == 0 and dy == 1) or (node.j == self.rows - 1 and dy == -1))

    # ------------------------------------------------------------------
    # routing

    def route_links(self, from_node, to_node):
        """Deterministic shortest path (BFS) as a list of link ids."""
        key = (from_node, to_node)
        cached = self._route_cache.get(key)
        if cached is not None:
            return cached
        if from_node == to_node:
            self._route_cache[key] = []
            return []
        prev = {from_node: None}
        queue = [from_node]
        head = 0
        found = False
        while head < len(queue):
            nid = queue[head]
            head += 1
            if nid == to_node:
                found = True
                break
            for lid in self.nodes[nid].links_out:
                nxt = self.links[lid].to_node.nid
                if nxt not in prev:
                    prev[nxt] = (nid, lid)
                    queue.append(nxt)
        route = []
        if found or to_node in prev:
            cur = to_node
            while cur != from_node:
                parent, lid = prev[cur]
                route.append(lid)
                cur = parent
            route.reverse()
        self._route_cache[key] = route
        return route

    def random_route_links(self, from_node, to_node, rng):
        """A uniformly random shortest path, as a list of link ids.

        On a grid every shortest path is a monotone staircase: some number
        of east/west steps and some number of north/south steps in any
        order.  Shuffling that multiset of steps picks each distinct path
        with equal probability, which spreads OD flows across parallel
        streets instead of piling them onto one BFS path.
        """
        a, b = self.nodes[from_node], self.nodes[to_node]
        di, dj = b.i - a.i, b.j - a.j
        steps = ([(1 if di > 0 else -1, 0)] * abs(di)
                 + [(0, 1 if dj > 0 else -1)] * abs(dj))
        rng.shuffle(steps)
        route = []
        cur = a
        for dx, dy in steps:
            nxt = self._node_grid[(cur.i + dx, cur.j + dy)]
            for lid in cur.links_out:
                if self.links[lid].to_node is nxt:
                    route.append(lid)
                    break
            cur = nxt
        return route

    # ------------------------------------------------------------------
    # geometry helpers

    def link_geometry(self, lid):
        """World-space segment ``((x1, y1), (x2, y2))`` of a link."""
        link = self.links[lid]
        a = link.from_node
        return ((a.x, a.y), (a.x + link.ux * link.length,
                             a.y + link.uy * link.length))

    def world_extent(self):
        """(width, height) of the drawn network in meters."""
        return (2 * self.margin + (self.cols - 1) * self.block,
                2 * self.margin + (self.rows - 1) * self.block)
