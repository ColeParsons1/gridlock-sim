"""Traffic-flow analysis harnesses built on :class:`Simulation`.

``shockwave_speeds`` measures the stop and start waves at a red light;
the stop wave should match Lighthill-Whitham-Richards theory,
``w = q / (k_jam - k)`` for arrival flow ``q`` at density ``k``, and the
start wave the empirical 10-20 km/h band.

``fundamental_diagram`` sweeps boundary demand and measures the
network-wide flow-density relationship: flow rises with density in free
flow, peaks at capacity, then falls as the grid congests.  Flow is
completed trips per hour; density is the time-mean number of vehicles in
the network per kilometre of street (both directions counted).
"""

import time

from .network import Network
from .sim import DemandMatrix, Simulation


def network_density(sim):
    """Time-mean vehicles per km of street over the run so far."""
    km = sum(link.length for link in sim.network.links) / 1000.0
    return sum(sim.link_vehicle_seconds) / max(sim.t, 1e-9) / km


def fundamental_diagram(demands, cols=5, rows=5, minutes=30.0, seed=1,
                        net_kw=None, **sim_kw):
    """Run one simulation per demand level (veh/h per side).

    ``net_kw`` goes to :class:`Network` (block, signal timing), the other
    keywords to :class:`Simulation` (dt, route_choice, ...).

    Returns a list of dicts with ``demand``, ``flow`` (veh/h), ``density``
    (veh/km), ``queued_end`` and ``wall_s``.
    """
    rows_out = []
    for demand in demands:
        net = Network(cols, rows, **(net_kw or {}))
        sim = Simulation(net, DemandMatrix({s: float(demand) for s in "NSEW"}),
                         seed=seed, duration=minutes * 60.0,
                         record_interval=1e9, **sim_kw)
        started = time.time()
        sim.run()
        rows_out.append({
            "demand": demand,
            "flow": len(sim.trips) / (sim.t / 3600.0),
            "density": network_density(sim),
            "queued_end": sim.ledger()["queued"],
            "wall_s": time.time() - started,
        })
    return rows_out


def peak(rows):
    """The row with the highest flow."""
    return max(rows, key=lambda r: r["flow"])


def format_diagram(rows):
    """Text table of a sweep, marking the capacity peak."""
    top = peak(rows)
    lines = ["demand/side  flow (veh/h)  density (veh/km)  queued at end",
             "-----------  ------------  ----------------  -------------"]
    for r in rows:
        lines.append("%11.0f  %12.0f  %16.1f  %13d%s"
                     % (r["demand"], r["flow"], r["density"], r["queued_end"],
                        "   <- peak" if r is top else ""))
    return "\n".join(lines)


def _slope(points):
    """Least-squares slope dy/dx of ``[(x, y), ...]``."""
    n = len(points)
    mx = sum(p[0] for p in points) / n
    my = sum(p[1] for p in points) / n
    sxx = sum((p[0] - mx) ** 2 for p in points)
    sxy = sum((p[0] - mx) * (p[1] - my) for p in points)
    return sxy / sxx


def shockwave_speeds(headway=2.5, cars=30, red=150.0, block=900.0, dt=0.5,
                     idm=None):
    """Measure the stop wave and the start (queue-discharge) wave in km/h.

    A platoon of ``cars`` arrives at free speed, one every ``headway``
    seconds, at a signal that stays red for ``red`` seconds on a long
    ``block``.  Each car's stopping time and place trace the stop wave
    running upstream; after the green, each car's start time and place
    trace the start wave.  The speeds are least-squares fits over the
    queue, returned with the queue length in cars.
    """
    net = Network(3, 2, block=block, ns_green=red - 3.0, ns_yellow=3.0,
                  ew_green=200.0, ew_yellow=3.0)
    sim = Simulation(net, demand=None, dt=dt, duration=red + 240.0,
                     record_interval=1e9, idm=idm)
    lid = net.entry_links_by_side["W"][0]
    # carry on through the signal to the next boundary node eastward
    exit_node = net.links[lid].to_node.nid + 1
    stops, starts = {}, {}
    resting = set()
    vehicles = []
    next_spawn = 0.0
    while sim.t < sim.duration:
        if len(vehicles) < cars and sim.t >= next_spawn - 1e-9:
            vehicles.append(sim.spawn_vehicle(lid, exit_node=exit_node,
                                              speed=sim.params.v0))
            next_spawn += headway
        sim.step()
        for v in vehicles:
            if sim.t <= red:
                # the last time a car comes to rest before the green is
                # when it joins the standing queue (earlier stops can come
                # from stop-and-go upstream of it)
                if v.speed < 0.5 and v.vid not in resting:
                    resting.add(v.vid)
                    stops[v.vid] = (sim.t, v.pos)
                elif v.speed >= 0.5:
                    resting.discard(v.vid)
            elif v.vid in resting and v.vid not in starts and v.speed > 1.0:
                starts[v.vid] = (sim.t, v.pos)
    queued = sorted(vid for vid in resting if vid in starts)
    if len(queued) < 3:
        raise ValueError("queue too short to measure a wave")
    stop_speed = -_slope([stops[v] for v in queued]) * 3.6
    start_speed = -_slope([starts[v] for v in queued]) * 3.6
    q = 3600.0 / headway                       # arrival flow, veh/h
    k = q / (sim.params.v0 * 3.6)              # arrival density, veh/km
    k_jam = 1000.0 / (sim.params.length + sim.params.s0)
    return {"stop_wave_kmh": stop_speed, "start_wave_kmh": start_speed,
            "lwr_stop_wave_kmh": q / (k_jam - k), "queue_cars": len(queued)}


def format_waves(rows):
    lines = ["headway (s)  arrival flow (veh/h)  stop wave (km/h)  "
             "LWR theory (km/h)  start wave (km/h)  queue",
             "-----------  --------------------  ----------------  "
             "-----------------  -----------------  -----"]
    for headway, r in rows:
        lines.append("%11.1f  %20.0f  %16.1f  %17.1f  %17.1f  %5d"
                     % (headway, 3600.0 / headway, r["stop_wave_kmh"],
                        r["lwr_stop_wave_kmh"], r["start_wave_kmh"],
                        r["queue_cars"]))
    return "\n".join(lines)


def saturation_flow(idm=None, cars=25, skip=4, dt=0.5):
    """Queue-discharge rate at a green light, in vehicles per hour of green.

    ``cars`` stand queued at a red light; when it turns green we time each
    stop-line crossing and, skipping the first ``skip`` cars (start-up lost
    time), convert the mean crossing headway into a flow.  Real urban
    signalized lanes discharge at roughly 1800 veh/h of green.
    Returns ``(flow_vph, mean_headway_s, lost_time_s)``.
    """
    red = 400.0
    net = Network(3, 2, block=400.0, ns_green=red - 3.0, ns_yellow=3.0,
                  ew_green=300.0, ew_yellow=3.0)
    sim = Simulation(net, demand=None, dt=dt, duration=red + 200.0,
                     record_interval=1e9, idm=idm)
    lid = net.entry_links_by_side["W"][0]
    exit_node = net.links[lid].to_node.nid + 1
    vehicles = []
    if cars * (sim.params.length + sim.params.s0) > 380.0:
        raise ValueError("at most %d cars fit the queue"
                         % int(380.0 / (sim.params.length + sim.params.s0)))
    while len(vehicles) < cars:
        lst = [v for v in sim.vehicles if v.link == lid]
        if not lst or min(v.pos for v in lst) > sim._entry_room + 0.5:
            vehicles.append(sim.spawn_vehicle(lid, exit_node=exit_node))
        sim.step()
    if sim.t >= red:
        raise ValueError("queue did not form before the green; use fewer cars")
    while sim.t < red:
        sim.step()
    crossings = []
    crossed = set()
    while sim.t < sim.duration and len(crossings) < cars:
        sim.step()
        for v in vehicles:
            if v.vid not in crossed and (v.link != lid or v.finished):
                crossed.add(v.vid)
                crossings.append(sim.t)
    if len(crossings) < skip + 3:
        raise ValueError("too few vehicles discharged to measure")
    crossings.sort()
    tail = crossings[skip:]
    headway = (tail[-1] - tail[0]) / (len(tail) - 1)
    lost = crossings[skip] - red - skip * headway
    return 3600.0 / headway, headway, lost
