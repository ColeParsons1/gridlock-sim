"""Vehicles and the Intelligent Driver Model (IDM) car-following law.

The IDM (Treiber, Hennecke, Helbing 2000) computes each vehicle's
acceleration from its own speed, the gap to its leader, and the speed
difference to the leader:

    a = a_max * [ 1 - (v / v0)^delta - (s* / s)^2 ]
    s* = s0 + max(0, v*T + v * dv / (2 * sqrt(a_max * b)))

where ``v0`` is the desired speed, ``T`` the desired time headway,
``s0`` the standstill gap, ``a_max``/``b`` comfortable acceleration and
deceleration, and ``delta`` the acceleration exponent.  With no leader in
range the model reduces to exponential-ish approach to ``v0`` -- free-road
behavior.  Stop lines and blocked intersections are modeled as stationary
leaders, which is how red lights produce smooth deceleration waves.
"""

import math


class IDMParams:
    """Parameter set shared by every vehicle (uniform driver population)."""

    __slots__ = ("v0", "T", "a_max", "b_comfort", "s0", "delta", "length")

    def __init__(self, v0=13.9, T=1.5, a_max=1.0, b_comfort=1.5, s0=2.0,
                 delta=4, length=5.0):
        self.v0 = float(v0)          # desired speed [m/s] (50 km/h)
        self.T = float(T)           # desired time headway [s]
        self.a_max = float(a_max)   # max acceleration [m/s^2]
        self.b_comfort = float(b_comfort)  # comfortable decel [m/s^2]
        self.s0 = float(s0)          # standstill gap [m]
        self.delta = int(delta)     # acceleration exponent
        self.length = float(length)  # vehicle length [m]


class Vehicle:
    """A single car moving along its route through the grid.

    ``pos`` is the front-bumper distance from the start node of the current
    link; ``speed`` is its magnitude along the link.  The route is a list
    of link ids ending at the vehicle's exit node.
    """

    __slots__ = ("vid", "route", "route_idx", "link", "pos", "speed",
                 "spawn_time", "distance", "entry_wait", "stops", "_a")

    def __init__(self, vid, route, link, pos, speed, spawn_time):
        self.vid = vid
        self.route = route
        self.route_idx = 0
        self.link = link
        self.pos = pos
        self.speed = speed
        self.spawn_time = spawn_time
        self.distance = 0.0  # total meters traveled (for trip stats)
        self.entry_wait = 0.0  # seconds spent queued outside the network
        self.stops = 0         # times it came to a halt after moving

    @property
    def next_link(self):
        """Link the vehicle will enter next, or None at the end of its route."""
        idx = self.route_idx + 1
        if idx < len(self.route):
            return self.route[idx]
        return None

    @property
    def finished(self):
        return self.route_idx >= len(self.route)


def free_road_acceleration(params, v):
    """IDM acceleration with no leader: approach the desired speed."""
    ratio = v / params.v0
    return params.a_max * (1.0 - ratio ** params.delta)


def idm_acceleration(params, v, gap, leader_speed):
    """Full IDM acceleration given the bumper-to-bumper gap to a leader.

    ``gap`` is distance from this vehicle's front bumper to the leader's
    rear bumper (or to a stop line / stationary obstacle).  The caller is
    responsible for passing a meaningful, nonnegative-ish gap; values are
    floored internally to keep the formula well conditioned.
    """
    if gap is None:
        return free_road_acceleration(params, v)
    gap = max(float(gap), 0.1)
    dv = v - leader_speed
    s_star = params.s0 + max(0.0, v * params.T
                            + v * dv / (2.0 * math.sqrt(params.a_max
                                                       * params.b_comfort)))
    return params.a_max * (1.0 - (v / params.v0) ** params.delta
                           - (s_star / gap) ** 2)


def make_idm(params):
    """A fast ``acc(v, gap, leader_speed)`` closure for one parameter set.

    It evaluates exactly the same expressions as :func:`idm_acceleration`
    (``gap=None`` meaning a free road), but with the parameters bound once
    as locals instead of looked up on every call; the simulation calls it
    for every vehicle on every tick.
    """
    v0 = params.v0
    T = params.T
    a_max = params.a_max
    s0 = params.s0
    delta = params.delta
    two_sqrt_ab = 2.0 * math.sqrt(a_max * params.b_comfort)

    def acc(v, gap, leader_speed):
        if gap is None:
            return a_max * (1.0 - (v / v0) ** delta)
        if gap < 0.1:
            gap = 0.1
        dyn = v * T + v * (v - leader_speed) / two_sqrt_ab
        s_star = s0 + (dyn if dyn > 0.0 else 0.0)
        return a_max * (1.0 - (v / v0) ** delta - (s_star / gap) ** 2)

    return acc


def integrate_free_road(params, v0_start, dt, steps):
    """Integrate the free-road IDM for ``steps`` ticks; returns speed list."""
    v = float(v0_start)
    speeds = []
    for _ in range(steps):
        a = free_road_acceleration(params, v)
        v = max(0.0, v + a * dt)
        speeds.append(v)
    return speeds
