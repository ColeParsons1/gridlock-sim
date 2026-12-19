"""Traffic-flow analysis harnesses built on :class:`Simulation`.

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
