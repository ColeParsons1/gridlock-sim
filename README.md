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
  | 600 | 2244 | 5.9 |
  | 1000 | 3756 | 11.6 |
  | **1200** | **4496 (peak)** | **17.0** |
  | 1600 | 4486 | 33.3 |
  | 2000 | 4184 | 43.4 |

  The classic shape: flow rises, peaks at **4496 veh/h at ~17 veh/km**,
  then falls ~7% as the grid congests toward jam density (~154 veh/km on
  a link). Reproduce the table exactly with `--sweep` (the library default
  yellow is 5 s; the CLI default is 4 s):

  ```
  $ python3 -m gridlock --sweep 200,600,1000,1200,1600,2000 --yellow 5
  gridlock-sim fundamental diagram: 5x5 grid, 30 simulated minutes per point, seed 1

  demand/side  flow (veh/h)  density (veh/km)  queued at end
  -----------  ------------  ----------------  -------------
          200           776               1.9              0
          600          2244               5.9              1
         1000          3756              11.6              0
         1200          4496              17.0              1   <- peak
         1600          4486              33.3            493
         2000          4184              43.4           1398

  6 runs in 21.0 s wall time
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

  saturation flow: 1432 veh/h of green (discharge headway 2.51 s, start-up lost time 5.4 s)
  ```

  The last line times 40 cars leaving a standing queue at green. It used
  to read 1029 veh/h: a car at the line treated a receiving link whose
  rear car was under 7 m in as a red light and braked. Cars now follow
  that rear car across the intersection, which also removed the
  tick-size dependence (1427 veh/h at `--dt 0.1`). The rest of the gap
  to the ~1800 veh/h/lane of real lanes is IDM calibration, which the
  driver options expose: `--headway 1.0 --accel 1.5` discharges at
  1895 veh/h of green, and on the default 20-minute run cuts mean delay
  from 69.9 s to 44.0 s (4338 veh/h).

  ```
  $ python3 -m gridlock --waves --headway 1.0 --accel 1.5 | tail -1
  saturation flow: 1895 veh/h of green (discharge headway 1.90 s, start-up lost time 4.4 s)
  ```
- **Signal timing, measured** (5x5, 30 min, 1200 veh/h/side, all else
  fixed, `--yellow 5`): green 15 s -> **3838 veh/h, 147.3 s mean delay**;
  green 25 s -> **4496 veh/h, 87.7 s**; green 45 s -> **4424 veh/h,
  87.6 s**. Short cycles lose capacity to yellow time; past ~25 s the
  longer red on the cross street cancels the gain.
- **Units tests** (`tests/`): IDM free-road speed (formula and in-sim),
  signal phase sequence/period/offsets, BFS route validity, minimum
  headway always greater than a car length, the no-lost-vehicles
  ledger, red lights holding cars, determinism per seed, metrics and
  viewer payload, plus the regressions listed under Tests — 62 tests,
  ~15 s.
- **Scale and speed**: 5x5 grids, thousands of vehicles, 30-minute
  simulated days — the default 20-minute 5x5 run (1,566 vehicles) plays
  back at **~630 simulated seconds per second** (2,400 ticks in 1.9 s);
  a saturated 30-minute run (2000 veh/h/side) integrates at **~275
  sim-seconds/second** (3,600 ticks in 6.5 s, down from 8.3 s before the
  IDM evaluation was bound to per-run locals, with byte-identical
  output).

The scoreboard is fully runnable:

```sh
python3 -m unittest discover -s tests -v    # 62 tests — see "Tests"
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
    offset (`offset_step * (i + j)`) for green waves; a node's cycle runs
    `offset_step` ahead of its west/north neighbour, so a negative step of
    block / speed favours eastbound and southbound traffic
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
    crosses into a link until the rear car there has cleared the
    intersection by a car length); on a green the car at the line follows
    that rear car across the intersection with IDM instead of stopping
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
ran 2400 ticks in 2.4 s wall time

simulated time   : 1200 s
vehicles         : 1566 arrived, 1566 spawned, 1384 completed, 182 still driving, 0 waiting to enter
peak in network  : 194 vehicles (peak entry queue 7)
throughput       : 4152.0 veh/h
trip time        : mean 107.9 s, median 99.5 s, p95 200.8 s
mean delay       : 69.9 s per trip, 1.90 stops per trip
entry wait       : mean 0.9 s, max 44.0 s (queued at the boundary)
hottest links    :
  link  28  (4,1)->(3,1)   57.0 veh/km  heat 0.40
  link  12  (4,0)->(4,1)   49.6 veh/km  heat 0.35
  link  20  (2,1)->(3,1)   40.4 veh/km  heat 0.28
  link  57  (2,3)->(1,3)   39.6 veh/km  heat 0.28
  link  13  (0,1)->(1,1)   35.7 veh/km  heat 0.25

wrote viewer.html (920 KB, 601 frames)
```

Other options:

```
python3 -m gridlock --grid 5x5 --minutes 30            # the spec'd default run
python3 -m gridlock --grid 8x6 --demand 1500 --seed 4  # bigger city, heavier demand
python3 -m gridlock --offset -8.6 --out wave.html      # eastbound/southbound green wave
python3 -m gridlock --green 35 --yellow 4 --record 1   # longer greens, finer replay
python3 -m gridlock --green-ns 30 --green-ew 20   # unequal split of the cycle
python3 -m gridlock --headway 1.0 --accel 1.5     # brisker IDM drivers (also --decel, --speed)
python3 -m gridlock --help
```

`--demand` is vehicles per hour entering from **each** side (default 1200).
`--sides N=1800,S=1800,E=400,W=400` sets each side separately (unlisted
sides get no demand):

```
$ python3 -m gridlock --sides N=1800,S=1800,E=400,W=400 --minutes 20 --out ''
gridlock-sim: 5x5 grid, 80 links, 4400 veh/h demand, seed 1
demand by side   : N 1800, E 400, S 1800, W 400
...
throughput       : 3747.0 veh/h
trip time        : mean 111.9 s, median 107.0 s, p95 203.4 s
mean delay       : 73.1 s per trip, 1.98 stops per trip
...
```

`--green-ns` / `--green-ew` split the cycle unevenly. With that north/south
heavy demand, the obvious move of giving north/south more green backfires,
because trips from every side spread to random boundary exits and the
east/west streets carry much of the load (20-minute runs, same demand):

| N/S green | E/W green | throughput (veh/h) | mean delay (s) |
|---|---|---|---|
| 40 | 10 | 1485 | 223.7 |
| 35 | 15 | 2280 | 179.3 |
| 30 | 20 | 3291 | 108.2 |
| 25 | 25 | 3747 | 73.1 |
| 20 | 30 | 3780 | 80.0 |

`--profile peak` reshapes demand over the run (0.5x at the start, 1.5x
at mid-run, 0.5x at the end; `ramp` goes 0.25x to 1.75x; both average
1x) and adds a per-5-minute table. Trip times keep rising after demand
peaks, because the queues built at the peak take time to drain:

```
$ python3 -m gridlock --minutes 30 --profile peak --out ''
...
by 5-minute window (peak demand profile):
  minutes     arrived  completed  veh/h   mean trip (s)
      0-5         268        171    2052           88.1
      5-10        388        332    3984          101.6
     10-15        498        441    5292          110.5
     15-20        506        457    5484          134.4
     20-25        419        437    5244          160.0
     25-30        288        375    4500          171.7
```

Push it to 1500+ on a 5x5 grid and entry queues start to grow — the grid
saturates. Trip time and delay only count time inside the network, so the
entry-wait line is what shows saturation: on a 3x3 grid at 2500 veh/h per
side only 477 of 1636 arrivals get in within 10 minutes:

```
$ python3 -m gridlock --grid 3x3 --minutes 10 --demand 2500 --out ''
...
vehicles         : 1636 arrived, 477 spawned, 251 completed, 226 still driving, 1159 waiting to enter
peak in network  : 242 vehicles (peak entry queue 1159)
...
entry wait       : mean 175.5 s, max 542.0 s (queued at the boundary)
...
```

### Stops and green waves

The summary counts stops per trip (a car slowing below 0.5 m/s after
moving). They show a signal progression working: with only eastbound
demand on an 8x2 grid, `offset_step = -8.63` s (120 m at 13.9 m/s) cuts
stops from 1.12 to 0.43 per trip and delay from 43.0 s to 22.0 s, while
the opposite sign (+8.63 s, a wave for westbound traffic) raises them to
1.88 and 59.0 s (`tests/test_sim.py` checks the direction). Earlier
README text suggested a positive `--offset 9`, which is the wrong sign
for eastbound and southbound traffic.

### Gridlock detection

If vehicles are in the network but none moves or leaves for 120 s
straight, the run is flagged as gridlocked; the summary gains a GRIDLOCK
line (and the viewer a "Gridlock from" row). A 2x2 grid flooded from
every side locks up in the classic ring pattern: each corner street fills
with cars waiting to turn into the next full street.

```
$ python3 -m gridlock --grid 2x2 --demand 3000 --minutes 30 --out ''
...
vehicles         : 5976 arrived, 145 spawned, 5 completed, 140 still driving, 5831 waiting to enter
...
GRIDLOCK         : no vehicle moved or left for 1402 s straight, first frozen from t=398 s
hottest links    :
  link   1  (0,0)->(0,1)  146.7 veh/km  heat 1.00
  link   6  (1,1)->(0,1)  145.9 veh/km  heat 1.00
  link   7  (1,1)->(1,0)  145.9 veh/km  heat 1.00
  link   0  (0,0)->(1,0)  145.6 veh/km  heat 1.00
  link   5  (0,1)->(0,0)  139.7 veh/km  heat 0.98
```

### Route choice

By default every car between the same entry and exit follows the one BFS
shortest path, which piles traffic onto a few streets. `--routes random`
gives each car a uniformly random shortest path instead (the arrival
schedule is unchanged, routes draw from their own RNG stream). On the
default 20-minute run that cuts the hottest link's density from 57.0 to
34.0 veh/km and mean delay from 69.9 s to 64.3 s:

```
$ python3 -m gridlock --grid 5x5 --minutes 20 --routes random --out ''
...
peak in network  : 166 vehicles (peak entry queue 7)
throughput       : 4278.0 veh/h
trip time        : mean 102.2 s, median 99.0 s, p95 183.4 s
mean delay       : 64.3 s per trip, 1.93 stops per trip
entry wait       : mean 0.8 s, max 15.0 s (queued at the boundary)
hottest links    :
  link  67  (0,4)->(1,4)   34.0 veh/km  heat 0.24
...
```

### Actuated signals

`--control maxpressure` replaces the fixed-time plans with max-pressure
control (Varaiya 2013): each intersection gives green to the axis whose
slowed cars waiting to cross most outnumber the cars on its exit streets,
holding a green for `--min-green` (20 s) to `--max-green` (60 s) seconds,
with a yellow on every switch. Measured against the default fixed plan
it does **not** win yet:

| run | control | throughput (veh/h) | mean delay (s) |
|---|---|---|---|
| `--minutes 30` | fixed | 4484 | 83.6 |
| `--minutes 30` | maxpressure | 4450 | 92.7 |
| `--sides N=1800,S=1800,E=400,W=400 --minutes 20` | fixed | 3747 | 73.1 |
| `--sides N=1800,S=1800,E=400,W=400 --minutes 20` | maxpressure | 3732 | 77.5 |

With a 10 s minimum green it switches so often that yellow time and
start-up losses drop throughput to 2118 veh/h on the 30-minute run. The
fixed plans all start in step, which is already a decent coordination
pattern on a uniform grid; beating it is on the roadmap.

### Machine-readable report

`--json PATH` writes the run's settings, every summary metric and the
5-minute windows, for comparing runs from a script:

```
$ python3 -m gridlock --minutes 10 --json run.json --out ''
...
wrote run.json

$ head -8 run.json
{
  "settings": {
    "grid": [
      5,
      5
    ],
    "minutes": 10.0,
    "seed": 1,
```

### Link time series as CSV

`--csv PATH` writes, for every recorded frame and every directed link,
the vehicle count, density and mean speed (empty for an empty link), for
plotting or analysis elsewhere:

```
$ python3 -m gridlock --grid 3x3 --minutes 5 --record 10 --csv links.csv --out ''
...
wrote links.csv (744 rows: 31 frames x 24 links)

$ grep -v ",0,0.0," links.csv | head -4
t,link,from,to,vehicles,density_veh_km,mean_speed_kmh
10.0,0,"0,0","1,0",2,16.67,12.1
10.0,1,"0,0","0,1",2,16.67,16.0
10.0,4,"1,0","1,1",1,8.33,28.3
```

## Viewing the replay in a browser

The repository ships a `viewer.html` from the 20-minute run above.

```
python3 -m http.server 8000
```

then open <http://localhost:8000/viewer.html>. (Opening the file directly
also works; it has no external dependencies.)

Controls: Play/Pause, a back (&larr;) and forward (Step) frame button,
speed 1x-16x, the scrubber, and the heat-overlay mode. Keyboard: space
plays or pauses, left/right arrows step one frame (Shift for 10), `+`/`-`
change speed, Home/End jump to the first or last frame.

Hovering a street highlights it and shows, in the "Street under cursor"
card, its link id and grid coordinates, its vehicles and density in the
current frame, and its run-average density and heat.

Legend: car colour = speed (red stopped, green free flow); street colour =
link density (dark empty, amber, red near jam); the small bars around each
intersection are the signal heads for the N/S and E/W approaches.

## Tests

```
$ python3 -m unittest discover -s tests -v
...
Ran 62 tests in 14.9s

OK
```

The suite covers: IDM free-road speed reached (both the formula and a car
in the running simulation), the signal phase sequence/period/durations and
offsets, BFS route validity, minimum headway always greater than a car
length, the no-lost-vehicles ledger, per-link stats counting vehicles that
just changed links, red lights holding cars, determinism for a seed, metric
helpers, and the viewer payload (parseable JSON, < 5 MB). Regression
tests also freeze the physics: the fundamental diagram's rise, interior
peak and fall; stop waves within 10% of LWR theory and start waves in
10-20 km/h; saturation flow above 1350 veh/h and independent of the tick
(the old intersection-braking bug); a green-wave offset cutting stops for
its direction only; and ring gridlock being detected. Further tests cover
entry-queue waits, random shortest-path routing, demand profiles and
5-minute windows, max-pressure signals, the exact fast IDM path, 2-wide
grids, CSV/JSON export, viewer controls and the link inspector, and CLI
validation.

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
  measures queue discharge (1432 veh/h of green with the defaults, 1895
  with `--headway 1.0 --accel 1.5`); choose new defaults against published
  urban saturation flows and re-measure the scoreboard with them.
- **Stop-wave fidelity** — the measured stop waves (10-14 km/h) sit at
  the low end of empirical values; investigate whether the 0.5 s tick
  and the bumper-gap guard smear the wave, and whether a variable-order
  integrator sharpens it.
- **Make actuated control pay off** — max-pressure control exists
  (`--control maxpressure`) but trails the synchronized fixed plan by
  4-9 s of delay; try queue-length weighting, coordination between
  neighbours and SCOOT-style offset adaptation, scored by the same
  fundamental-diagram harness.
- Turning-movement-aware signals (protected left phases) and turn lanes,
  multi-lane links with lane changing (MOBIL).
- Route choice that reacts to congestion (dynamic user equilibrium),
  after the physics work above.

## License

MIT — see [LICENSE](LICENSE).
