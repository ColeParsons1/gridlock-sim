"""Command-line entry point: ``python3 -m gridlock --grid 5x5 --minutes 30``."""

import argparse
import json
import sys
import time

from .analysis import (format_diagram, format_waves, fundamental_diagram,
                       saturation_flow, shockwave_speeds)
from .metrics import (format_summary, format_windows, summarize, windows,
                      write_link_csv)
from .network import MIN_BLOCK, Network
from .sim import PROFILES, DemandMatrix, Simulation
from .vehicles import IDMParams
from .viewer import write_viewer


def parse_grid(text):
    try:
        cols, rows = (int(p) for p in text.lower().split("x"))
    except ValueError:
        raise argparse.ArgumentTypeError("grid must look like 5x5")
    if cols < 2 or rows < 2:
        raise argparse.ArgumentTypeError("grid must be at least 2x2")
    return cols, rows


def parse_sides(text):
    """``N=1500,S=1500,E=600`` -> {'N': 1500.0, ...} (unlisted sides: 0)."""
    rates = {}
    for part in text.split(","):
        side, sep, value = part.strip().partition("=")
        side = side.strip().upper()
        if not sep or side not in ("N", "S", "E", "W"):
            raise argparse.ArgumentTypeError(
                "--sides takes SIDE=VEH_PER_HOUR pairs, e.g. N=1500,S=1500,E=600")
        if side in rates:
            raise argparse.ArgumentTypeError("side %s given twice" % side)
        try:
            rate = float(value)
        except ValueError:
            raise argparse.ArgumentTypeError("rate for %s is not a number" % side)
        if rate < 0:
            raise argparse.ArgumentTypeError("rate for %s must be >= 0" % side)
        rates[side] = rate
    return rates


def build_parser():
    p = argparse.ArgumentParser(
        prog="python3 -m gridlock",
        description="IDM traffic microsimulation on a signalized street grid.")
    p.add_argument("--grid", type=parse_grid, default=(5, 5),
                   help="intersections as COLSxROWS (default 5x5)")
    p.add_argument("--minutes", type=float, default=30.0,
                   help="simulated minutes (default 30)")
    p.add_argument("--seed", type=int, default=1, help="RNG seed (default 1)")
    p.add_argument("--demand", type=float, default=1200.0,
                   help="vehicles/hour entering from EACH side (default 1200)")
    p.add_argument("--sides", type=parse_sides, metavar="N=..,S=..,E=..,W=..",
                   help="per-side demand in veh/h, overriding --demand; "
                        "unlisted sides get none")
    p.add_argument("--profile", choices=sorted(PROFILES), default="flat",
                   help="demand over time: flat, peak (0.5x -> 1.5x at mid-run "
                        "-> 0.5x) or ramp (0.25x -> 1.75x); all average 1x")
    p.add_argument("--block", type=float, default=120.0,
                   help="block length in meters (default 120)")
    p.add_argument("--green", type=float, default=25.0,
                   help="green seconds per axis (default 25)")
    p.add_argument("--green-ns", type=float, metavar="SECONDS",
                   help="north/south green, overriding --green")
    p.add_argument("--green-ew", type=float, metavar="SECONDS",
                   help="east/west green, overriding --green")
    p.add_argument("--control", choices=("fixed", "maxpressure"),
                   default="fixed",
                   help="fixed-time signals (default) or actuated max-pressure "
                        "control, which picks the green axis from live queues")
    p.add_argument("--min-green", type=float, default=20.0,
                   help="max-pressure: shortest green in seconds (default 20)")
    p.add_argument("--max-green", type=float, default=60.0,
                   help="max-pressure: longest green in seconds (default 60)")
    p.add_argument("--yellow", type=float, default=4.0,
                   help="yellow seconds per axis (default 4)")
    p.add_argument("--offset", type=float, default=0.0,
                   help="signal offset step per (i+j) in seconds; a node's "
                        "cycle runs this much ahead of its west/north "
                        "neighbour, so -BLOCK/SPEED (e.g. -8.6) makes a green "
                        "wave for eastbound and southbound traffic")
    p.add_argument("--routes", choices=("fixed", "random"), default="fixed",
                   help="one BFS shortest path per OD pair (fixed) or a random "
                        "shortest path per car (random)")
    p.add_argument("--headway", type=float, default=1.5,
                   help="IDM desired time headway T in seconds (default 1.5)")
    p.add_argument("--accel", type=float, default=1.0,
                   help="IDM maximum acceleration a in m/s^2 (default 1.0)")
    p.add_argument("--decel", type=float, default=1.5,
                   help="IDM comfortable deceleration b in m/s^2 (default 1.5)")
    p.add_argument("--speed", type=float,
                   help="desired speed in km/h (default 50, i.e. 13.9 m/s)")
    p.add_argument("--dt", type=float, default=0.5, help="tick in seconds")
    p.add_argument("--record", type=float, default=2.0,
                   help="seconds between replay frames (default 2)")
    p.add_argument("--sweep", metavar="D1,D2,...",
                   help="instead of one run, sweep these per-side demands and "
                        "print the fundamental diagram (flow vs density)")
    p.add_argument("--waves", action="store_true",
                   help="measure stop and start shockwave speeds at a red "
                        "light for several arrival headways, then exit")
    p.add_argument("--json", metavar="PATH",
                   help="also write the run's settings, summary metrics and "
                        "5-minute windows as JSON")
    p.add_argument("--csv", metavar="PATH",
                   help="also write per-link vehicles, density and mean speed "
                        "for every recorded frame as CSV")
    p.add_argument("--out", default="viewer.html",
                   help="replay HTML path (default viewer.html; '' to skip)")
    return p


def driver(args):
    """IDM parameters from the driver options."""
    v0 = IDMParams().v0 if args.speed is None else args.speed / 3.6
    return IDMParams(v0=v0, T=args.headway, a_max=args.accel,
                     b_comfort=args.decel)


def greens(args):
    """(north/south, east/west) green seconds after per-axis overrides."""
    return (args.green if args.green_ns is None else args.green_ns,
            args.green if args.green_ew is None else args.green_ew)


def run_sweep(args):
    cols, rows = args.grid
    ns, ew = greens(args)
    print("gridlock-sim fundamental diagram: %dx%d grid, %g simulated minutes "
          "per point, seed %d\n" % (cols, rows, args.minutes, args.seed))
    started = time.time()
    rows_out = fundamental_diagram(
        args.sweep, cols=cols, rows=rows, minutes=args.minutes, seed=args.seed,
        net_kw=dict(block=args.block, ns_green=ns, ns_yellow=args.yellow,
                    ew_green=ew, ew_yellow=args.yellow,
                    offset_step=args.offset, control=args.control,
                    min_green=args.min_green, max_green=args.max_green),
        dt=args.dt, route_choice=args.routes, idm=driver(args))
    print(format_diagram(rows_out))
    print("\n%d runs in %.1f s wall time" % (len(rows_out), time.time() - started))
    return 0


def validate(parser, args):
    """Reject values the simulator cannot run with a clear usage error."""
    checks = [
        (args.minutes > 0, "--minutes must be positive"),
        (args.demand >= 0, "--demand must be zero or more veh/h"),
        (args.block >= MIN_BLOCK,
         "--block must be at least %g m (room for a queue of cars)" % MIN_BLOCK),
        (args.green > 0 and args.yellow > 0,
         "--green and --yellow must be positive seconds"),
        (all(g is None or g > 0 for g in (args.green_ns, args.green_ew)),
         "--green-ns and --green-ew must be positive seconds"),
        (0.05 <= args.dt <= 1.0,
         "--dt must be between 0.05 and 1.0 s (IDM integration step)"),
        (args.record >= args.dt,
         "--record must be at least one tick (--dt %g s)" % args.dt),
        (0.3 <= args.headway <= 4.0, "--headway must be 0.3-4.0 s"),
        (0.2 <= args.accel <= 5.0 and 0.5 <= args.decel <= 6.0,
         "--accel must be 0.2-5.0 and --decel 0.5-6.0 m/s^2"),
        (args.speed is None or 10.0 <= args.speed <= 130.0,
         "--speed must be 10-130 km/h"),
        (0 < args.min_green <= args.max_green,
         "--min-green must be positive and no more than --max-green"),
    ]
    for ok, message in checks:
        if not ok:
            parser.error(message)
    if args.sweep is not None:
        try:
            args.sweep = [float(x) for x in args.sweep.split(",") if x.strip()]
        except ValueError:
            parser.error("--sweep must be comma-separated numbers, e.g. 200,600,1000")
        if not args.sweep or min(args.sweep) < 0:
            parser.error("--sweep needs one or more demands >= 0")


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    validate(parser, args)
    cols, rows = args.grid
    if args.sweep is not None:
        return run_sweep(args)
    if args.waves:
        rows_out = [(h, shockwave_speeds(headway=h, dt=args.dt,
                                         idm=driver(args)))
                    for h in (2.5, 3.0, 4.0, 6.0)]
        print("gridlock-sim shockwaves: 30-car platoon at a 150 s red light, "
              "900 m block\n")
        print(format_waves(rows_out))
        flow, headway, lost = saturation_flow(driver(args), dt=args.dt,
                                              cars=40)
        print("\nsaturation flow: %.0f veh/h of green (discharge headway %.2f s, "
              "start-up lost time %.1f s)" % (flow, headway, lost))
        return 0
    ns, ew = greens(args)
    net = Network(cols, rows, block=args.block, ns_green=ns,
                  ns_yellow=args.yellow, ew_green=ew,
                  ew_yellow=args.yellow, offset_step=args.offset,
                  control=args.control, min_green=args.min_green,
                  max_green=args.max_green)
    demand = DemandMatrix(args.sides if args.sides is not None
                          else {side: args.demand for side in "NSEW"},
                          profile=args.profile)
    sim = Simulation(net, demand, seed=args.seed, dt=args.dt,
                     duration=args.minutes * 60.0,
                     record_interval=args.record, route_choice=args.routes,
                     idm=driver(args))
    print("gridlock-sim: %dx%d grid, %d links, %.0f veh/h demand, seed %d"
          % (cols, rows, len(net.links), demand.total(), args.seed))
    if args.control == "maxpressure":
        print("signal control   : max pressure (green %g-%g s, yellow %g s)"
              % (args.min_green, args.max_green, args.yellow))
    elif ns != ew:
        print("signal plan      : N/S green %g s, E/W green %g s, yellow %g s, "
              "cycle %g s" % (ns, ew, args.yellow, ns + ew + 2 * args.yellow))
    if args.sides is not None:
        print("demand by side   : %s" % ", ".join(
            "%s %.0f" % (side, demand.rates.get(side, 0.0)) for side in "NESW"))
    started = time.time()
    sim.run()
    print("ran %d ticks in %.1f s wall time\n"
          % (int(round(sim.duration / sim.dt)), time.time() - started))
    print(format_summary(summarize(sim), net))
    if args.profile != "flat":
        print("\nby 5-minute window (%s demand profile):" % args.profile)
        print(format_windows(windows(sim)))
    if args.json:
        report = {
            "settings": {
                "grid": [cols, rows], "minutes": args.minutes,
                "seed": args.seed, "block_m": args.block,
                "demand_vph": demand.rates, "profile": args.profile,
                "routes": args.routes, "control": args.control,
                "green_ns_s": ns, "green_ew_s": ew, "yellow_s": args.yellow,
                "offset_step_s": args.offset, "dt_s": args.dt,
            },
            "summary": summarize(sim),
            "windows": windows(sim),
        }
        with open(args.json, "w") as fh:
            json.dump(report, fh, indent=2)
        print("\nwrote %s" % args.json)
    if args.csv:
        n = write_link_csv(sim, args.csv)
        print("\nwrote %s (%d rows: %d frames x %d links)"
              % (args.csv, n, len(sim.frames), len(net.links)))
    if args.out:
        size = write_viewer(sim, args.out)
        print("\nwrote %s (%.0f KB, %d frames)" % (args.out, size / 1024.0,
                                                   len(sim.frames)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
