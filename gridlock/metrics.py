"""Congestion analytics computed from a finished :class:`Simulation`.

* throughput   -- completed trips per hour of simulated time
* trip time    -- mean / median / 95th percentile door-to-door seconds
* delay        -- trip time minus free-flow time (route length / v0)
* entry wait   -- time arrivals spent queued at the boundary before they
                  could enter (not part of trip time, which starts at
                  spawn); grows without bound once the grid saturates
* per-link heat -- time-mean density (veh/km) and a 0..1 heat value
                   relative to jam density, plus vehicles discharged
"""


def percentile(values, q):
    """Linear-interpolated percentile (``q`` in [0, 100]) of a list."""
    if not values:
        return 0.0
    data = sorted(values)
    if len(data) == 1:
        return float(data[0])
    pos = (len(data) - 1) * (q / 100.0)
    lo = int(pos)
    hi = min(lo + 1, len(data) - 1)
    frac = pos - lo
    return data[lo] * (1.0 - frac) + data[hi] * frac


def jam_density(params):
    """Bumper-to-bumper standstill density in vehicles per km."""
    return 1000.0 / (params.length + params.s0)


def link_heat(sim):
    """Per-link list of dicts: lid, density (veh/km), heat (0..1), departures."""
    elapsed = max(sim.t, 1e-9)
    jam = jam_density(sim.params)
    out = []
    for link in sim.network.links:
        mean_vehicles = sim.link_vehicle_seconds[link.lid] / elapsed
        density = mean_vehicles / (link.length / 1000.0)
        out.append({
            "lid": link.lid,
            "density": density,
            "heat": min(1.0, density / jam),
            "departures": sim.link_departures[link.lid],
        })
    return out


def windows(sim, window=300.0):
    """Per time window: arrivals, completed trips, mean trip time.

    Returns a list of dicts with ``start`` and ``end`` (s), ``arrived``,
    ``completed``, ``throughput_vph`` and ``mean_trip_s``.
    """
    n = max(1, int(-(-sim.t // window)))
    rows = [{"start": k * window, "end": min((k + 1) * window, sim.t),
             "arrived": 0, "completed": 0, "_times": []} for k in range(n)]
    for t, _ in sim.arrivals[:sim._next_arrival]:
        rows[min(int(t // window), n - 1)]["arrived"] += 1
    for tr in sim.trips:
        row = rows[min(int((tr.end_time - 1e-9) // window), n - 1)]
        row["completed"] += 1
        row["_times"].append(tr.trip_time)
    for row in rows:
        times = row.pop("_times")
        span = max(row["end"] - row["start"], 1e-9)
        row["throughput_vph"] = round(row["completed"] * 3600.0 / span, 1)
        row["mean_trip_s"] = round(sum(times) / len(times), 1) if times else 0.0
    return rows


def format_windows(rows):
    lines = ["  minutes     arrived  completed  veh/h   mean trip (s)"]
    for r in rows:
        lines.append("  %5.0f-%-5.0f %7d  %9d  %6.0f  %13.1f"
                     % (r["start"] / 60, r["end"] / 60, r["arrived"],
                        r["completed"], r["throughput_vph"], r["mean_trip_s"]))
    return "\n".join(lines)


def write_link_csv(sim, path):
    """Write the per-link time series of every recorded frame as CSV.

    Columns: ``t`` (s), ``link``, ``from``/``to`` grid coordinates as
    ``i,j``, ``vehicles``, ``density_veh_km`` and ``mean_speed_kmh``
    (empty when the link is empty).  Returns the number of data rows.
    """
    import csv
    net = sim.network
    rows = 0
    with open(path, "w", newline="") as fh:
        out = csv.writer(fh)
        out.writerow(["t", "link", "from", "to", "vehicles",
                      "density_veh_km", "mean_speed_kmh"])
        for (t, _, counts, _), speeds in zip(sim.frames, sim.link_speeds):
            for link in net.links:
                c = counts[link.lid]
                v = speeds[link.lid]
                out.writerow([t, link.lid,
                              "%d,%d" % (link.from_node.i, link.from_node.j),
                              "%d,%d" % (link.to_node.i, link.to_node.j), c,
                              round(c / (link.length / 1000.0), 2),
                              "" if v is None else round(v * 3.6, 1)])
                rows += 1
    return rows


def summarize(sim):
    """Headline metrics for a run as a plain dict (JSON-serializable)."""
    trips = sim.trips
    times = [tr.trip_time for tr in trips]
    delays = [tr.delay for tr in trips]
    hours = max(sim.t, 1e-9) / 3600.0
    heat = link_heat(sim)
    hottest = sorted(heat, key=lambda h: (-h["density"], h["lid"]))[:5]
    ledger = sim.ledger()
    waits, still_queued = sim.entry_waits()
    all_waits = waits + still_queued
    return {
        "sim_seconds": round(sim.t, 1),
        "arrived": ledger["arrived"],
        "spawned": ledger["spawned"],
        "completed": ledger["completed"],
        "active_end": ledger["active"],
        "queued_end": ledger["queued"],
        "active_peak": sim.active_peak,
        "queued_peak": sim.queued_peak,
        "throughput_vph": round(len(trips) / hours, 1),
        "mean_trip_s": round(sum(times) / len(times), 1) if times else 0.0,
        "median_trip_s": round(percentile(times, 50), 1),
        "p95_trip_s": round(percentile(times, 95), 1),
        "mean_delay_s": round(sum(delays) / len(delays), 1) if delays else 0.0,
        "mean_stops": round(sum(tr.stops for tr in trips) / len(trips), 2)
        if trips else 0.0,
        "mean_entry_wait_s": round(sum(all_waits) / len(all_waits), 1)
        if all_waits else 0.0,
        "max_entry_wait_s": round(max(all_waits), 1) if all_waits else 0.0,
        "longest_standstill_s": round(sim.longest_standstill_s, 1),
        "gridlock_at_s": (None if sim.gridlock_at is None
                          else round(sim.gridlock_at, 1)),
        "hottest_links": [{"lid": h["lid"], "density": round(h["density"], 1),
                           "heat": round(h["heat"], 3)} for h in hottest],
    }


def format_summary(summary, network):
    """Human-readable multi-line report for the CLI."""
    lines = [
        "simulated time   : %.0f s" % summary["sim_seconds"],
        "vehicles         : %d arrived, %d spawned, %d completed, "
        "%d still driving, %d waiting to enter"
        % (summary["arrived"], summary["spawned"], summary["completed"],
           summary["active_end"], summary["queued_end"]),
        "peak in network  : %d vehicles (peak entry queue %d)"
        % (summary["active_peak"], summary["queued_peak"]),
        "throughput       : %.1f veh/h" % summary["throughput_vph"],
        "trip time        : mean %.1f s, median %.1f s, p95 %.1f s"
        % (summary["mean_trip_s"], summary["median_trip_s"],
           summary["p95_trip_s"]),
        "mean delay       : %.1f s per trip, %.2f stops per trip"
        % (summary["mean_delay_s"], summary["mean_stops"]),
        "entry wait       : mean %.1f s, max %.1f s (queued at the boundary)"
        % (summary["mean_entry_wait_s"], summary["max_entry_wait_s"]),
    ]
    if summary.get("gridlock_at_s") is not None:
        lines.append("GRIDLOCK         : no vehicle moved or left for %.0f s "
                     "straight, first frozen from t=%.0f s"
                     % (summary["longest_standstill_s"], summary["gridlock_at_s"]))
    lines += [
        "hottest links    :",
    ]
    for h in summary["hottest_links"]:
        link = network.links[h["lid"]]
        a, b = link.from_node, link.to_node
        lines.append("  link %3d  (%d,%d)->(%d,%d)  %5.1f veh/km  heat %.2f"
                     % (h["lid"], a.i, a.j, b.i, b.j, h["density"], h["heat"]))
    return "\n".join(lines)
