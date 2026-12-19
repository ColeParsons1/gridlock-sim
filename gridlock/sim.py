"""Fixed-tick traffic simulation over a signalized grid.

Every tick (default 0.5 s) the simulation:

1. moves due arrivals from the pre-drawn demand schedule into per-link
   entry queues ("vertical queues" outside the network),
2. builds per-link vehicle orderings (sorted by position) and spawns the
   head of each entry queue whose stop-line area is clear,
3. computes each vehicle's IDM acceleration against either its leader or
   the downstream stop line (red signal, yellow when it can still stop,
   or a full receiving link),
4. integrates speed and position with a collision guard that never lets a
   bumper gap close below a small positive margin,
5. moves vehicles that reached their stop line across the intersection
   (only when permitted and only when the receiving link has room), and
   retires vehicles that complete the final link of their route,
6. accumulates per-link stats from the post-transfer state and (at a
   coarser interval) records replay frames for the HTML viewer.

Arrivals are pre-drawn from a seeded exponential process per entry link,
so the demand ledger is exact: every generated arrival is either spawned
or still queued, and every spawned vehicle is either active or completed.
No vehicle is ever created or destroyed outside that ledger.
"""

from collections import deque
import random

from .network import EW_YELLOW, NS_YELLOW
from .vehicles import IDMParams, Vehicle, make_idm

SIDES = ("E", "N", "S", "W")

# Phase code per node used by the compact replay format.
PHASE_CODES = {"ns_green": "G", "ns_yellow": "Y", "ew_green": "g",
               "ew_yellow": "y"}

ROUTE_CHOICES = ("fixed", "random")

STOP_SPEED = 0.5  # m/s: falling below this after moving counts as a stop

LANE_OFFSET = 3.0  # meters to the right of the street centerline


# Named demand profiles: (fraction of the run, rate multiplier) breakpoints,
# linearly interpolated.  Each averages 1.0 over the run, so a profile
# reshapes demand in time without changing the total.
PROFILES = {
    "flat": ((0.0, 1.0), (1.0, 1.0)),
    "peak": ((0.0, 0.5), (0.5, 1.5), (1.0, 0.5)),       # rush hour mid-run
    "ramp": ((0.0, 0.25), (1.0, 1.75)),                 # steadily building
}


def profile_multiplier(profile, frac):
    """Interpolated multiplier of ``profile`` at ``frac`` (0..1) of the run."""
    points = PROFILES[profile] if isinstance(profile, str) else profile
    if frac <= points[0][0]:
        return points[0][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if frac <= x1:
            return y0 + (y1 - y0) * (frac - x0) / (x1 - x0)
    return points[-1][1]


class DemandMatrix:
    """Entry-side vehicle rates (veh/hour) feeding the grid boundary.

    ``profile`` (a name from ``PROFILES`` or a list of breakpoints) varies
    every rate over the run, e.g. ``"peak"`` builds to 1.5x the rate at
    mid-run and falls back to 0.5x.
    """

    def __init__(self, rates=None, profile="flat"):
        rates = rates or {side: 600.0 for side in SIDES}
        if isinstance(profile, str) and profile not in PROFILES:
            raise ValueError("unknown demand profile %r (choose from %s)"
                             % (profile, ", ".join(sorted(PROFILES))))
        self.profile = profile
        self.rates = dict(rates)
        for side, rate in self.rates.items():
            if side not in SIDES:
                raise ValueError("unknown entry side %r" % (side,))
            if rate < 0:
                raise ValueError("rates must be nonnegative")

    def total(self):
        return sum(self.rates.values())

    def sample_arrivals(self, network, rng, duration):
        """Pre-draw all arrival (time, link) pairs, sorted by time.

        Per entry link, headways are exponential with the side's rate split
        evenly over that side's links.  The draw order is fixed (sides in
        sorted order, links in network order), so the schedule is a pure
        function of the RNG state.  A non-flat profile is applied by
        thinning: draw at the profile's peak rate, keep each arrival with
        probability multiplier / peak multiplier.
        """
        points = (PROFILES[self.profile] if isinstance(self.profile, str)
                  else self.profile)
        top = max(m for _, m in points)
        flat = all(m == top for _, m in points)
        arrivals = []
        for side in sorted(self.rates):
            rate = self.rates[side]
            links = network.entry_links_by_side[side]
            if rate <= 0 or not links:
                continue
            per_link_rate = (rate / 3600.0) / len(links)
            if flat:
                for lid in links:
                    t = rng.expovariate(per_link_rate)
                    while t < duration:
                        arrivals.append((t, lid))
                        t += rng.expovariate(per_link_rate)
                continue
            for lid in links:
                t = rng.expovariate(per_link_rate * top)
                while t < duration:
                    keep = profile_multiplier(points, t / duration) / top
                    if rng.random() < keep:
                        arrivals.append((t, lid))
                    t += rng.expovariate(per_link_rate * top)
        arrivals.sort(key=lambda item: (item[0], item[1]))
        return arrivals


class Trip:
    """Completed trip record used by the analytics layer."""

    __slots__ = ("vid", "trip_time", "free_flow_time", "route_length",
                 "delay", "entry_wait", "end_time", "stops")

    def __init__(self, vid, trip_time, free_flow_time, route_length,
                 entry_wait=0.0):
        self.vid = vid
        self.trip_time = trip_time      # in the network: spawn to exit
        self.free_flow_time = free_flow_time
        self.route_length = route_length
        self.delay = trip_time - free_flow_time
        self.entry_wait = entry_wait    # queued at the boundary before spawn
        self.end_time = None            # simulation time the trip ended
        self.stops = 0                  # halts after moving (see Vehicle)


class Simulation:
    """One seeded, deterministic run over a :class:`Network`."""

    def __init__(self, network, demand=None, seed=1, dt=0.5,
                 duration=1800.0, record_interval=4.0, idm=None,
                 track_min_gap=False, route_choice="fixed"):
        if dt <= 0 or duration <= 0 or record_interval <= 0:
            raise ValueError("dt, duration and record_interval must be positive")
        if route_choice not in ROUTE_CHOICES:
            raise ValueError("route_choice must be one of %s"
                             % ", ".join(ROUTE_CHOICES))
        self.route_choice = route_choice
        # routes draw from their own stream so switching route choice
        # leaves the arrival schedule and exit draws untouched
        self.route_rng = random.Random("routes-%d" % seed)
        self.network = network
        self.demand = demand
        self.dt = float(dt)
        self.duration = float(duration)
        self.record_interval = float(record_interval)
        self.params = idm or IDMParams()
        self._idm = make_idm(self.params)
        self.track_min_gap = bool(track_min_gap)
        self.min_bumper_gap = float("inf")
        self._entry_room = self.params.length + self.params.s0
        self.rng = random.Random(seed)

        n_links = len(network.links)
        self.vehicles = []
        self.frames = []
        self.link_speeds = []   # per frame: mean speed per link (m/s) or None
        self.link_vehicle_seconds = [0.0] * n_links
        self.link_departures = [0] * n_links
        self.trips = []
        self.spawned = 0
        self.completed = 0
        self.queued_peak = 0
        self.active_peak = 0
        # a network-wide standstill this long counts as gridlock
        self.gridlock_after = 120.0
        self.standstill_s = 0.0
        self.longest_standstill_s = 0.0
        self.gridlock_at = None   # time the first gridlock began

        self.arrivals = (demand.sample_arrivals(network, self.rng,
                                               self.duration)
                         if demand is not None else [])
        self._next_arrival = 0
        self.queues = {lid: deque() for lid in range(n_links)}

        self.t = 0.0
        self._next_record = 0.0
        self._next_vid = 0

    # ------------------------------------------------------------------
    # spawning

    def _spawn_vehicle(self, lid, exit_node=None, speed=0.0):
        """Create a vehicle at the start of entry link ``lid``.

        The route is the entry link itself followed by a shortest path
        from its downstream node to a randomly drawn boundary exit: the
        one fixed BFS path (``route_choice="fixed"``) or a uniformly random
        one of all shortest paths (``"random"``).
        """
        link = self.network.links[lid]
        if exit_node is None:
            exit_node = self._draw_exit_node(link.from_node.nid)
        if self.route_choice == "random":
            tail = self.network.random_route_links(link.to_node.nid,
                                                   exit_node, self.route_rng)
        else:
            tail = self.network.route_links(link.to_node.nid, exit_node)
        route = [lid] + list(tail)
        veh = Vehicle(self._next_vid, route, lid, 0.0, float(speed), self.t)
        self._next_vid += 1
        self.vehicles.append(veh)
        self.spawned += 1
        return veh

    def _draw_exit_node(self, exclude_node):
        exits = self.network.exit_nodes
        if len(exits) > 1 and exclude_node in exits:
            exits = [n for n in exits if n != exclude_node]
        return self.rng.choice(exits)

    def spawn_vehicle(self, lid, exit_node=None, speed=0.0):
        """Public hook (used by tests) to inject one vehicle at ``t``."""
        return self._spawn_vehicle(lid, exit_node, speed)

    # ------------------------------------------------------------------
    # stepping

    def _signal_holds(self, veh):
        """True when the signal ahead of ``veh`` tells it to stop.

        Red always holds.  Yellow holds only a vehicle that can still
        stop comfortably before the line (the classic dilemma-zone rule).
        """
        if veh.next_link is None:
            return False  # end of route: the vehicle simply exits
        link = self.network.links[veh.link]
        signal = link.to_node.signal
        if not signal.allows(self.t, link.axis):
            phase = signal.phase(self.t)
            yellow = NS_YELLOW if link.axis == "ns" else EW_YELLOW
            if phase != yellow:
                return True
            gap = link.length - veh.pos
            stopping = veh.speed * veh.speed / (2.0 * self.params.b_comfort)
            if stopping < gap:
                return True
        return False

    def _blocked_at_stop_line(self, veh, next_link, min_pos_next):
        """True when ``veh`` may not cross its downstream stop line now:
        the signal holds it, or the rear car of the receiving link has not
        yet cleared the intersection by a car length."""
        if next_link is None:
            return False
        if self._signal_holds(veh):
            return True
        return min_pos_next[next_link] < self.params.length + 0.1

    def _update_actuated_signals(self, by_link):
        """Feed each max-pressure signal its per-axis pressure: vehicles
        queued on the axis's approaches minus vehicles on its exits."""
        net = self.network
        links = net.links
        for node in net.nodes:
            p = {"ns": 0.0, "ew": 0.0}
            for lid in net.links_in[node.nid]:
                # only cars that must cross this intersection, and are
                # slowed or stopped by it, are waiting for green
                p[links[lid].axis] += sum(
                    1 for v in by_link[lid]
                    if v.next_link is not None and v.speed < 3.0)
            for lid in node.links_out:
                p[links[lid].axis] -= len(by_link[lid]) * 0.5
            node.signal.update(self.t, p["ns"], p["ew"])

    def _build_orderings(self):
        by_link = [[] for _ in self.network.links]
        for veh in self.vehicles:
            by_link[veh.link].append(veh)
        for lst in by_link:
            if len(lst) > 1:
                lst.sort(key=lambda v: v.pos)
        return by_link

    def step(self):
        dt = self.dt
        params = self.params
        acc = self._idm
        links = self.network.links
        t = self.t
        length = params.length

        # 1. arrivals ------------------------------------------------
        while (self._next_arrival < len(self.arrivals)
               and self.arrivals[self._next_arrival][0] <= t):
            _, lid = self.arrivals[self._next_arrival]
            self._next_arrival += 1
            self.queues[lid].append(t)

        # 2. orderings + spawning -------------------------------------
        by_link = self._build_orderings()
        for lid in sorted(self.queues):
            queue = self.queues[lid]
            if not queue:
                continue
            lst = by_link[lid]
            rear = lst[0].pos if lst else float("inf")
            if rear >= self._entry_room + 0.5:
                arrived_at = queue.popleft()
                veh = self._spawn_vehicle(lid)
                veh.entry_wait = t - arrived_at
                lst.insert(0, veh)
        queued = sum(len(q) for q in self.queues.values())
        if queued > self.queued_peak:
            self.queued_peak = queued
        min_pos_next = [(lst[0].pos if lst else float("inf"))
                        for lst in by_link]

        if self.network.control == "maxpressure":
            self._update_actuated_signals(by_link)

        # 3. accelerations --------------------------------------------
        a_floor = -3.5 * params.b_comfort
        for lid, lst in enumerate(by_link):
            stop_line = links[lid].length
            for idx, veh in enumerate(lst):
                if idx + 1 < len(lst):
                    leader = lst[idx + 1]
                    gap = leader.pos - length - veh.pos
                    a = acc(veh.speed, gap, leader.speed)
                elif veh.next_link is None:
                    a = acc(veh.speed, None, 0.0)
                elif self._signal_holds(veh):
                    a = acc(veh.speed,
                                         stop_line - veh.pos, 0.0)
                else:
                    # follow the rear car of the receiving link across the
                    # intersection, as a driver would on a green
                    ahead = by_link[veh.next_link]
                    if ahead:
                        rear_car = ahead[0]
                        gap = stop_line - veh.pos + rear_car.pos - length
                        a = acc(veh.speed, gap,
                                             rear_car.speed)
                    else:
                        a = acc(veh.speed, None, 0.0)
                veh._a = a if a > a_floor else a_floor

        # 4. integration + collision guard ----------------------------
        moved = 0.0
        completed_before = self.completed
        for lid, lst in enumerate(by_link):
            stop_line = links[lid].length
            for idx, veh in enumerate(lst):
                was_moving = veh.speed >= STOP_SPEED
                veh.speed = max(0.0, veh.speed + veh._a * dt)
                new_pos = veh.pos + veh.speed * dt
                if idx + 1 < len(lst):
                    leader = lst[idx + 1]
                    limit = leader.pos - length - 0.1
                    if new_pos > limit:
                        new_pos = max(veh.pos, limit)
                        veh.speed = min(veh.speed, leader.speed)
                if new_pos > stop_line and self._blocked_at_stop_line(
                        veh, veh.next_link, min_pos_next):
                    new_pos = min(max(veh.pos, stop_line - 0.25), stop_line)
                    veh.speed = 0.0
                if was_moving and veh.speed < STOP_SPEED:
                    veh.stops += 1
                move = new_pos - veh.pos
                if move > 0.0:
                    veh.distance += move
                    moved += move
                veh.pos = new_pos
                veh._a = 0.0

        # 5. transfers and completions --------------------------------
        for lid in range(len(links)):
            lst = by_link[lid]
            link_len = links[lid].length
            for veh in reversed(lst):  # front bumper first
                if veh.pos < link_len - 1e-9:
                    break
                next_link = veh.next_link
                if next_link is None:
                    route_len = sum(links[l].length for l in veh.route)
                    free_flow = route_len / params.v0
                    trip = Trip(veh.vid, t + dt - veh.spawn_time, free_flow,
                                route_len, veh.entry_wait)
                    trip.end_time = t + dt
                    trip.stops = veh.stops
                    self.trips.append(trip)
                    veh.route_idx = len(veh.route)  # marks finished
                    self.link_departures[lid] += 1
                    self.completed += 1
                    continue
                if self._blocked_at_stop_line(veh, next_link, min_pos_next):
                    veh.pos = link_len - 0.25
                    veh.speed = 0.0
                    continue
                overshoot = veh.pos - link_len
                # Never land on top of the rearmost car of the next link.
                room = min_pos_next[next_link] - length - 0.1
                veh.pos = max(0.0, min(overshoot, room))
                veh.link = next_link
                veh.route_idx += 1
                self.link_departures[lid] += 1
                min_pos_next[next_link] = veh.pos
        self.vehicles = [v for v in self.vehicles
                         if v.route_idx < len(v.route)]
        if len(self.vehicles) > self.active_peak:
            self.active_peak = len(self.vehicles)

        # gridlock watch: vehicles in the network yet nobody moved or left
        if self.vehicles and moved < 1e-6 and self.completed == completed_before:
            self.standstill_s += dt
            if self.standstill_s > self.longest_standstill_s:
                self.longest_standstill_s = self.standstill_s
            if self.gridlock_at is None and self.standstill_s >= self.gridlock_after:
                self.gridlock_at = t + dt - self.standstill_s
        else:
            self.standstill_s = 0.0

        # 6. stats (from the post-transfer state) ----------------------
        lvs = self.link_vehicle_seconds
        for veh in self.vehicles:
            lvs[veh.link] += dt
        if self.track_min_gap:
            gap = self._min_bumper_gap()
            if gap < self.min_bumper_gap:
                self.min_bumper_gap = gap

        self.t = t + dt

        if self.t >= self._next_record - 1e-9:
            self._record_frame()
            self._next_record += self.record_interval

    def _min_bumper_gap(self):
        """Smallest same-link bumper gap in the current state."""
        by_link = {}
        for veh in self.vehicles:
            by_link.setdefault(veh.link, []).append(veh.pos)
        worst = float("inf")
        length = self.params.length
        for positions in by_link.values():
            positions.sort()
            for a, b in zip(positions, positions[1:]):
                gap = b - a - length
                if gap < worst:
                    worst = gap
        return worst

    # ------------------------------------------------------------------
    # recording

    def vehicle_xy(self, veh):
        """World position of a vehicle, offset to the right-hand lane."""
        link = self.network.links[veh.link]
        node = link.from_node
        x = node.x + link.ux * veh.pos - link.uy * LANE_OFFSET
        y = node.y + link.uy * veh.pos + link.ux * LANE_OFFSET
        return x, y

    def _record_frame(self):
        net = self.network
        counts = [0] * len(net.links)
        speed_sum = [0.0] * len(net.links)
        positions = []
        for veh in self.vehicles:
            counts[veh.link] += 1
            speed_sum[veh.link] += veh.speed
            x, y = self.vehicle_xy(veh)
            positions.extend((int(round(x)), int(round(y)),
                              int(round(veh.speed))))
        phases = "".join(PHASE_CODES[n.signal.phase(self.t)]
                         for n in net.nodes)
        self.frames.append((round(self.t, 1), positions, counts, phases))
        self.link_speeds.append([round(s / c, 2) if c else None
                                 for s, c in zip(speed_sum, counts)])

    # ------------------------------------------------------------------
    # running

    def run(self, progress=None):
        steps = int(round(self.duration / self.dt))
        for k in range(steps):
            self.step()
            if progress is not None and k % 600 == 0:
                progress(self)
        return self

    def entry_waits(self):
        """Seconds each spawned vehicle waited at the boundary, plus the
        (still growing) waits of arrivals queued right now."""
        spawned = [tr.entry_wait for tr in self.trips]
        spawned += [v.entry_wait for v in self.vehicles]
        queued = [self.t - a for q in self.queues.values() for a in q]
        return spawned, queued

    def ledger(self):
        """Demand conservation ledger at the current time."""
        queued = sum(len(q) for q in self.queues.values())
        return {"arrived": self._next_arrival, "spawned": self.spawned,
                "queued": queued, "active": len(self.vehicles),
                "completed": self.completed}
