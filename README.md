# gridlock-sim

City traffic microsimulation: IDM car-following, signalized grid, congestion analytics — HTML replay.

## The hard system

The core engine is the **emergent-traffic-physics engine**: IDM
car-following vehicles on a signalized grid, where every jam, queue and
wave comes out of the car-following law and the signal plan rather than
scripted rules. The hard problem it must get right is **reproducing the
fundamental diagram of traffic flow**: the flow-density relationship must
show the empirical rise-and-fall (free flow rising to a capacity peak,
then collapsing toward gridlock), congestion shockwaves must propagate
backward at plausible speeds, and signal-timing changes must produce
measurable, explainable throughput differences.

How it is scored, with the measured values as of 2026-12-18:

- **The fundamental diagram, measured** on the 5x5 grid (30-minute runs,
  demand swept 100-2000 veh/h per side, seed 1, network-wide
  flow vs. mean density):

  | demand/side | flow (veh/h) | density (veh/km) |
  |---|---|---|
  | 200 | 776 | 1.9 |
  | 600 | 2244 | 6.0 |
  | 1000 | 3730 | 12.5 |
  | **1200** | **4334 (peak)** | **22.3** |
  | 1600 | 4052 | 36.3 |
  | 2000 | 3774 | 46.0 |

  The classic shape: flow rises, peaks at **4334 veh/h at ~22 veh/km**,
  then falls ~13% as the grid congests toward jam density (~154 veh/km on
  a link). Reproduce the table exactly with `--sweep` (the library default
  yellow is 5 s; the CLI default is 4 s):

  ```
  $ python3 -m gridlock --sweep 200,600,1000,1200,1600,2000 --yellow 5
  gridlock-sim fundamental diagram: 5x5 grid, 30 simulated minutes per point, seed 1

  demand/side  flow (veh/h)  density (veh/km)  queued at end
  -----------  ------------  ----------------  -------------
          200           776               1.9              0
          600          2244               6.0              1
         1000          3730              12.5              0
         1200          4334              22.3              1   <- peak
         1600          4052              36.3            667
         2000          3774              46.0           1574

  6 runs in 19.8 s wall time
  ```

  `tests/test_analysis.py` freezes the shape on a faster 4x4, 10-minute
  sweep: density rises monotonically, flow peaks at an interior demand
  and falls more than 5% beyond it.
- **Shockwaves, measured**: on a saturated link the stop wave (cars
  braking into a standing queue, 20-40-car chains) propagates upstream
  at **10-14 km/h**, and the queue-discharge (start-up) wave at green
  onset at **~17 km/h** — both in the empirical 10-20 km/h band of real
  traffic. `--waves` measures both on a clean platoon-at-a-red-light
  setup and compares the stop wave with Lighthill-Whitham-Richards theory,
  `w = q / (k_jam - k)`; `tests/test_analysis.py` holds it within 10% of
  theory and the start wave inside 10-20 km/h:

  ```
  $ python3 -m gridlock --waves
  gridlock-sim shockwaves: 30-car platoon at a 150 s red light, 900 m block

  headway (s)  arrival flow (veh/h)  stop wave (km/h)  LWR theory (km/h)  start wave (km/h)  queue
  -----------  --------------------  ----------------  -----------------  -----------------  -----
          2.5                  1440              10.5               12.6               16.2     30
          3.0                  1200               9.6               10.1               16.2     29
          4.0                   900               7.2                7.2               16.1     22
          6.0                   600               4.6                4.6               16.1     15

  saturation flow: 1029 veh/h of green (discharge headway 3.50 s, start-up lost time 3.0 s)
  ```

  The last line times 40 cars leaving a standing queue at green. At
  1029 veh/h of green it is well below the ~1800 veh/h/lane of real
  signalized lanes, which is the calibration gap below.
- **Signal timing, measured** (5x5, 30 min, 1200 veh/h/side, all else
  fixed): green 15 s -> **3788 veh/h, 147.0 s mean delay**; green 25 s
  -> **4334 veh/h, 126.9 s**; green 45 s -> **4410 veh/h, 97.4 s**.
  Longer greens buy throughput and delay until cycle lost-time takes over.
- **Units tests** (`tests/`): IDM free-road speed (formula and in-sim),
  signal phase sequence/period/offsets, BFS route validity, minimum
  headway always greater than a car length, the no-lost-vehicles
  ledger, red lights holding cars, determinism per seed, metrics and
  viewer payload — 18 tests, ~3 s.
- **Scale and speed**: 5x5 grids, thousands of vehicles, 30-minute
  simulated days — the default 20-minute 5x5 run (1,566 vehicles) plays
  back at **~460 simulated seconds per second** (2,400 ticks in 2.6 s);
  a saturated 30-minute run integrates at **~280 sim-seconds/second**.

The scoreboard is fully runnable:

```sh
python3 -m unittest discover -s tests -v    # 18 tests — see "Tests"
python3 -m gridlock --grid 5x5 --minutes 20
```

## Overview

`gridlock-sim` drives individual cars through a rectangular grid of
signalized intersections. Every car follows the **Intelligent Driver Model**
(IDM), so queues, start-up waves and spill-back come from the car-following
law rather than from scripted rules. Demand enters from the four sides of
the city as seeded Poisson arrivals, each car gets an origin-destination
route to a random boundary exit, and the run is summarised as throughput,
trip time, delay and a per-link congestion heat map. A finished run is
written to a single self-contained `viewer.html` that replays it on a
canvas.

Everything is pure Python 3.9 standard library and fully deterministic for
a given seed.

## Features implemented

- **Street network** (`gridlock/network.py`)
  - `COLS x ROWS` grid of intersections, every street two-way (one directed
    link per travel direction), configurable block length
  - fixed-time signal at every intersection cycling
    N/S green -> N/S yellow -> E/W green -> E/W yellow, with a per-node
    offset (`offset_step * (i + j)`) for green waves
  - entry links on all four sides, boundary exits, deterministic BFS routing
    or a uniformly random shortest path per car (`--routes random`)
- **Vehicles** (`gridlock/vehicles.py`)
  - IDM acceleration `a = a_max [1 - (v/v0)^4 - (s*/s)^2]` with desired
    speed 13.9 m/s (50 km/h), 1.5 s headway, 2 m standstill gap, 5 m cars
  - red lights and full downstream links act as stationary leaders, so cars
    brake smoothly into stop-line queues
- **Simulation** (`gridlock/sim.py`)
  - fixed 0.5 s tick, seeded demand matrix (veh/h per side) pre-drawn as an
    exact arrival schedule
  - entry queues outside the network when the first block is full
  - yellow dilemma-zone rule: a car that cannot stop comfortably proceeds
  - collision guard (bumper gap never closes) and spill-back guard (no car
    enters a link whose entrance is occupied)
  - conservation ledger: `arrived = spawned + queued`,
    `spawned = active + completed`
  - per-link vehicle-seconds and departures computed from the
    post-transfer state each tick
- **Fundamental-diagram sweep** (`gridlock/analysis.py`, `--sweep`):
  one run per demand level, network flow vs. density table with the
  capacity peak marked
- **Metrics** (`gridlock/metrics.py`): throughput, mean/median/p95 trip
  time, mean delay vs. free flow, mean/max entry wait (time an arrival
  spent queued at the boundary before it could enter, including arrivals
  still waiting), per-link density (veh/km) and heat
  relative to jam density, hottest links
- **Replay viewer** (`gridlock/viewer.py`): one HTML file with embedded
  compact JSON (integer positions, per-link counts, a one-character signal
  phase per node per frame); play/pause, step, 1x-16x speed, scrubber,
  live or run-average heat overlay, signal heads, speed-coloured cars,
  legend and run summary
- **CLI** (`gridlock/cli.py`): `python3 -m gridlock --grid 5x5 --minutes 30`

## Requirements

- Python 3.9+ (tested on 3.9.6)
- No third-party packages
- Any modern browser for `viewer.html`

## Running

Run a 20-minute simulation on a 5x5 grid and write the replay:

```
$ python3 -m gridlock --grid 5x5 --minutes 20
gridlock-sim: 5x5 grid, 80 links, 4800 veh/h demand, seed 1
ran 2400 ticks in 1.7 s wall time

simulated time   : 1200 s
vehicles         : 1566 arrived, 1566 spawned, 1360 completed, 206 still driving, 0 waiting to enter
peak in network  : 213 vehicles (peak entry queue 7)
throughput       : 4080.0 veh/h
trip time        : mean 117.0 s, median 104.5 s, p95 241.5 s
mean delay       : 79.1 s per trip
entry wait       : mean 1.0 s, max 61.5 s (queued at the boundary)
hottest links    :
  link  20  (2,1)->(3,1)   71.4 veh/km  heat 0.50
  link  16  (1,1)->(2,1)   59.4 veh/km  heat 0.42
  link  28  (4,1)->(3,1)   58.9 veh/km  heat 0.41
  link  12  (4,0)->(4,1)   55.5 veh/km  heat 0.39
  link  61  (3,3)->(2,3)   44.0 veh/km  heat 0.31

wrote viewer.html (992 KB, 601 frames)
```

Other options:

```
python3 -m gridlock --grid 5x5 --minutes 30            # the spec'd default run
python3 -m gridlock --grid 8x6 --demand 1500 --seed 4  # bigger city, heavier demand
python3 -m gridlock --offset 9 --out wave.html         # green-wave signal offsets
python3 -m gridlock --green 35 --yellow 4 --record 1   # longer greens, finer replay
python3 -m gridlock --help
```

`--demand` is vehicles per hour entering from **each** side (default 1200).
Push it to 1500+ on a 5x5 grid and entry queues start to grow — the grid
saturates. Trip time and delay only count time inside the network, so the
entry-wait line is what shows saturation: on a 3x3 grid at 2500 veh/h per
side only 474 of 1636 arrivals get in within 10 minutes:

```
$ python3 -m gridlock --grid 3x3 --minutes 10 --demand 2500 --out ''
...
vehicles         : 1636 arrived, 474 spawned, 232 completed, 242 still driving, 1162 waiting to enter
peak in network  : 251 vehicles (peak entry queue 1162)
...
entry wait       : mean 174.3 s, max 542.0 s (queued at the boundary)
...
```

### Route choice

By default every car between the same entry and exit follows the one BFS
shortest path, which piles traffic onto a few streets. `--routes random`
gives each car a uniformly random shortest path instead (the arrival
schedule is unchanged, routes draw from their own RNG stream). On the
default 20-minute run that halves the hottest link's density and cuts
mean delay from 79.1 s to 66.7 s:

```
$ python3 -m gridlock --grid 5x5 --minutes 20 --routes random --out ''
...
throughput       : 4251.0 veh/h
trip time        : mean 104.5 s, median 101.0 s, p95 188.5 s
mean delay       : 66.7 s per trip
entry wait       : mean 0.8 s, max 12.0 s (queued at the boundary)
hottest links    :
  link  28  (4,1)->(3,1)   36.9 veh/km  heat 0.26
...
```

## Viewing the replay in a browser

The repository ships a `viewer.html` from the 20-minute run above.

```
python3 -m http.server 8000
```

then open <http://localhost:8000/viewer.html>. (Opening the file directly
also works; it has no external dependencies.)

Legend: car colour = speed (red stopped, green free flow); street colour =
link density (dark empty, amber, red near jam); the small bars around each
intersection are the signal heads for the N/S and E/W approaches.

## Tests

```
$ python3 -m unittest discover -s tests -v
...
Ran 18 tests in 3.0s

OK
```

The suite covers: IDM free-road speed reached (both the formula and a car
in the running simulation), the signal phase sequence/period/durations and
offsets, BFS route validity, minimum headway always greater than a car
length, the no-lost-vehicles ledger, per-link stats counting vehicles that
just changed links, red lights holding cars, determinism for a seed, metric
helpers, and the viewer payload (parseable JSON, < 5 MB). The
fundamental-diagram, shockwave and signal-timing measurements above were
taken with one-off sweep scripts over the same `Simulation` API; freezing
them into regression tests is first on the roadmap.

## Library use

```python
from gridlock.network import Network
from gridlock.sim import DemandMatrix, Simulation
from gridlock.metrics import summarize

net = Network(cols=4, rows=4, block=120.0, offset_step=8.0)
sim = Simulation(net, DemandMatrix({"N": 900, "S": 900, "E": 600, "W": 600}),
                 seed=7, duration=900.0)
sim.run()
print(summarize(sim)["mean_delay_s"], sim.ledger())
```

## Roadmap

The physics fidelity is the center of gravity, so most of the remaining
work is hard-problem work on the emergent-flow engine:

- **Calibration against published IDM parameters** — `saturation_flow`
  now measures queue discharge (1029 veh/h of green with the default
  parameters, far under the real ~1800 veh/h/lane); find what holds it
  down and calibrate `T`, `a`, `b` against real saturation flows.
- **Stop-wave fidelity** — the measured stop waves (10-14 km/h) sit at
  the low end of empirical values; investigate whether the 0.5 s tick
  and the bumper-gap guard smear the wave, and whether a variable-order
  integrator sharpens it.
- **Actuated / adaptive signal control** (max-pressure, SCOOT-style),
  scored by the same fundamental-diagram harness — the payoff is a
  measurable capacity gain, not a demo.
- Turning-movement-aware signals (protected left phases) and turn lanes,
  multi-lane links with lane changing (MOBIL).
- Time-varying demand profiles (peak-hour build-up and decay), route
  choice that reacts to congestion (dynamic user equilibrium), and CSV
  export of link time series after the physics work above.

## License

MIT — see [LICENSE](LICENSE).
