# Adaptive Traffic Corridor with Green-Wave Coordination

**CSCI 377** · Yinson Tso, Pavel Jimenez-Bravo

**Project report:** [Google Doc](https://docs.google.com/document/d/1JgJrJxGx9CTmuYRdYeHhZ0HRME5gcDVQ5O6eLpszxVU/edit?usp=sharing)

This is a Python simulation of a 5-light 3rd Avenue corridor. It compares a fixed-timing
baseline against adaptive controllers built from the algorithms in the project PDF:
HeapSort lane ordering, greedy phase allocation, and green-wave offsets. The separate
visualizer shows fixed timing alongside two adaptive runs, one using HeapSort and one
using QuickSort, with animated sorting-step comparisons. The adaptive visualizer runs
include an illustrative delay per sorting operation so their traffic effects can be compared.
The core simulation also models
emergency vehicles (center lane, cars move aside); the visualizer leaves them out.
Traffic demand comes from **real NYC DOT counts**. The 1,000,000 vehicle records the project
calls for are produced from
those counts by **Monte Carlo simulation**.

## Quick start

Create and activate a virtual environment first:

**macOS / Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
```

**Windows PowerShell**

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
```

Then install the dependencies and run the project:

```bash
python -m pip install -r requirements.txt
python build_dataset.py      # ~20 s  download NYC data, clean it, generate 1,000,000 vehicles
python run_demo.py           # ~45 s  CORE DEMO: corridor simulation, 4 controllers, stress test
python run_benchmarks.py     # ~2.5 min  FULL SUITE: the PDF's benchmark table (--quick: under a minute)
python run_visualizer.py     # ~45 s  VISUALIZER: fixed timing vs adaptive HeapSort and QuickSort
python -m unittest discover -s tests -v    # correctness tests
```

Needs Python 3.10 or newer (built and tested on 3.14). Every script runs from any folder.

## What's in the folder

```
CSC 377 PROJECT/
├── CSCI 377 Traffic Light Project Description (2).pdf
├── README.md               <- this file
├── build_dataset.py        <- builds data/ (download -> clean -> Monte Carlo)
├── run_demo.py             <- CORE DEMO   (simulation + throughput / wait vs baseline)
├── run_benchmarks.py       <- FULL SUITE  (insert / delete / search / sort, N up to 1,000,000)
├── run_visualizer.py       <- VISUALIZER  (fixed vs adaptive, records the simulation)
├── corridor/               <- the shared Python package
│   ├── config.py           every tunable number and file path, in one place
│   ├── data_pipeline.py    download + clean the NYC counts
│   ├── monte_carlo.py      turns hourly counts into individual vehicles
│   ├── sorting.py          HeapSort, iterative random-pivot QuickSort, Timsort
│   ├── queues.py           FIFO lane, HeapSort priority lane, emergency min-heap
│   ├── controllers.py      fixed-timing baseline + adaptive greedy / green-wave controller
│   ├── simulation.py       the 5-intersection corridor simulation and its metrics
│   ├── trace.py            records a run second by second for the visualizer
│   ├── benchmarks.py       timing harness (the PDF's Timing Methodology)
│   └── plotting.py         charts
├── data/                   <- see data/README.md for every column and cleaning rule
│   ├── raw/                the NYC download, untouched (42,756 rows)
│   ├── real/               cleaned real counts (42,746 rows) + calibration days
│   └── monte_carlo/        vehicles_1M.csv (1,000,000 vehicles) + validation report
├── results/                <- charts and tables written by the scripts
│   ├── dataset/            real vs Monte Carlo demand
│   ├── demo/               simulation results
│   └── benchmarks/         benchmark table + Big-O plots
├── visualizer/             <- index.html (the page) + trace.js (written by run_visualizer.py)
└── tests/test_core.py
```

## Project components

The project has a data-generation path, a simulation engine, and separate ways to
compare or visualize its results:

- **Dataset generation:** `build_dataset.py` calls `corridor/data_pipeline.py` to
  download and clean NYC DOT counts, then `corridor/monte_carlo.py` uses those
  counts to generate individual vehicle records. The column meanings and
  cleaning decisions are in `data/README.md`.
- **Configuration:** `corridor/config.py` centralizes the corridor geometry,
  signal timings, demand-generation settings, and modeling assumptions.
- **Vehicles, lanes, and sorting:** `corridor/simulation.py` models vehicles and
  intersections; `corridor/queues.py` provides first-in-first-out lanes,
  priority-sorted lanes, and an emergency-vehicle min-heap. Priority lanes sort
  by waiting-time priority (with an emergency bonus in the core simulation) and
  use vehicle ID to break ties. The sorting implementations and their optional
  comparison/write counters are in `corridor/sorting.py`.
- **Signal controllers:** `corridor/controllers.py` contains the fixed-timing
  baseline and adaptive controller. The adaptive controller chooses a green
  using weighted waiting queues, can coordinate greens for a platoon, and has
  optional emergency preemption.
- **Simulation runs:** `run_demo.py` runs the core controller comparisons and
  stress scenario. `corridor/simulation.py` advances the simulation, moves cars
  between lights according to their speeds, and collects wait and throughput
  metrics.
- **Algorithm benchmarks:** `run_benchmarks.py` exercises supported operations
  and data structures at different input sizes and orders. The harness is in
  `corridor/benchmarks.py`; `corridor/plotting.py` creates result charts.
- **Visualizer:** `run_visualizer.py` records fixed-timing, HeapSort, and
  QuickSort runs. `corridor/trace.py` captures events without changing the
  simulation, and `visualizer/index.html` with generated `visualizer/trace.js`
  replays those records in the browser.
- **Results and tests:** `data/` contains source and generated datasets;
  `results/` contains script outputs; `tests/test_core.py` checks the simulation,
  algorithms, and trace behavior.

## Two levels, so you can choose

The code is split so the team can decide what to present. Both levels share the
`corridor/` package.

| | Core demo: `run_demo.py` | Full suite: `run_benchmarks.py` |
|---|---|---|
| PDF sections | Project Description, Algorithms 1-3, "throughput vs baseline" | Data Structures & Operations Benchmark, Timing Methodology, "runtime plots vs Big-O" |
| What it runs | All 1M vehicles through 4 controllers, a rush-hour stress test, and a sorting preview | 4 operations x 3 structures x 4 sizes x 3 input orders x 5 trials |
| Run time | ~45 s | ~2.5 min |
| Output | `results/demo/` | `results/benchmarks/` |

## The visualizer (`run_visualizer.py`)

`python run_visualizer.py` takes about 45 seconds, then opens `visualizer/index.html` in your
browser. Three corridors replay the same normal-traffic arrivals second by second
(emergency vehicles are left out):

- **Top, always the same:** normal traffic. The fixed-timing baseline (90-second plan,
  uncoordinated offsets, first-come-first-served lanes, no sorting).
- **Middle and bottom:** adaptive HeapSort and QuickSort corridors. They use the same arrivals,
  greedy adaptive controller, and priority rule. Their sorting algorithms produce the same
  final vehicle order, but their operation counts differ. The visualizer models a 10 ms delay
  per comparison or list write so the effect of sorting work can be seen in traffic. This is illustrative,
  not measured hardware latency. **Measured sort time** is the elapsed time around the
  Python sorting calls. **Mean delay / sort** is instead the average simulated delay for
  one executed lane sort (the queue must contain at least two cars), based on the operation
  counts and 10 ms assumption. (Timsort is compared in the benchmarks only.)
- **Sorting steps:** paired bar views animate HeapSort's heapify/extract process and
  QuickSort's pivot/partition process on the same captured lane queue. A bar is one car;
  its height shows its priority rank. Blue marks active indices, amber the QuickSort pivot,
  and green the HeapSort sorted suffix. These views demonstrate sorting, not cars moving on
  the road.
- **Three 30-minute scenarios:** the evening rush (Wednesday 5:00-5:30 pm, the busiest half
  hour in the dataset), the 1.5x stress test from `run_demo.py`, and a quiet night (2:00-2:30 am).
- **Street view:** stop lines show each signal; queues build and clear along 3rd Ave.
- **Live numbers** under each corridor show average wait for trips finished by the playhead,
  cars queued now, and trips finished since the window began. Vehicles still queued when a
  run stops are included in both the trace and the queue count. The headline counts all cars
  that joined a queue during the selected window and gives average waits among the trips each
  run completed, with those completion counts shown.
- Adaptive corridors also show measured sort time and mean modeled delay per sort. Both
  summarize the **full simulation run**, not only the visible 30-minute window; the measured
  time varies by machine, and the fixed baseline does no sorting. The chart compares queued
  cars in all three corridors. Click the chart to jump in time.
- Shortcuts: Space play/pause, arrows 10 s, Shift + arrows 1 min.

The two sort metrics answer different questions. **Measured sort time** is total elapsed
wall-clock time accumulated around the Python sorting calls over the full simulation run, so
it can vary with the computer and run. **Mean delay / sort** is an assumed simulation cost:
total modeled sorting delay divided by the number of executed lane sorts over that same full
run (a lane is sorted only when it has at least two cars). Each comparison and list write adds
10 ms; for example, 20 comparisons and 10 writes produce 300 ms of modeled delay for that
sort. The delay holds the lane before releases, which can shift car departures, queue lengths,
and subsequent arrivals. It is a way to make the algorithm-work difference visible, not a
claim about real traffic or the algorithms' hardware latency.

`run_visualizer.py` simulates each adaptive run with the illustrative sorting delay above.
**The browser replays; it doesn't re-simulate.** `run_corridor(..., recorder=...)` writes down every queue
join, release, lane change, and signal change (`corridor/trace.py`), and the page only draws those
recordings. Tests check that a recording matches its simulation, including lane changes; ordinary
traffic stops on red and yields during emergency crossings, and each lane keeps the 2 s saturation
headway. The folder works offline;
without internet the page falls back to the system font.

The four-controller comparison and its reported results are produced by `run_demo.py`; the
visualizer separately compares fixed timing against adaptive HeapSort and QuickSort runs.

## Where each part of the PDF lives

| PDF item | Code |
|---|---|
| 1M-record vehicle generator | `monte_carlo.generate_vehicles(n)` -> `data/monte_carlo/vehicles_1M.csv` |
| Vehicle ID, arrival timestamp, velocity, lane, emergency flag | columns `vehicle_id`, `arrival_time`, `velocity_mph`, `lane`, `is_emergency` |
| Diverse traffic regimes (sparse off-peak to rush hour) | the real hourly demand curve, the `regime` column, and `monte_carlo.generate_window(..., demand_scale=)` for stress tests |
| HeapSort queue ordering (wait time + emergency weight) | `sorting.heapsort`, used by `queues.PriorityLane.reorder` |
| QuickSort (random pivot, iterative) | `sorting.quicksort` |
| Timsort | `sorting.timsort` (`list.sort`, the same algorithm as `sorted`) |
| Greedy phase allocation (vehicle count x mean wait) | `controllers.AdaptiveController._decide` |
| Green-wave offsets, delta_t = distance / target speed | `AdaptiveController._notify_downstream` and `add_window`; `green_wave_offsets()` for the fixed plan |
| Emergency ETA tracking (min-heap) | `queues.EmergencyHeap`; adaptive signal preemption is disabled |
| Fixed-timing baseline | `controllers.FixedTimeController` |
| Throughput and average queue wait | `simulation._metrics` |
| Insert / delete / search / sort benchmark table | `corridor/benchmarks.py`, `run_benchmarks.py` |
| `perf_counter_ns`, 5 trials, median, random / sorted / reversed | `corridor/benchmarks.py` |
| The PDF's `benchmark()` snippet | `benchmarks.benchmark()`, same code |

## The dataset in one paragraph

The original dataset is NYC DOT's
[Traffic Volume Counts (Historical)](https://data.cityofnewyork.us/Transportation/Traffic-Volume-Counts-Historical-/btm5-ppia/about_data)
(`btm5-ppia`). It has 42,756 rows. Each row is one street segment, one direction, one day,
with 24 hourly counts, adding up to **451 million counted vehicles** from
2012-2021. That's plenty of volume, but **no individual vehicles**. The Monte Carlo
generator closes the gap:

1. For each simulated day, pick a random real counted day. The avenue samples
   Manhattan 3rd Ave northbound, and the cross streets sample Manhattan numbered streets.
2. Draw Poisson arrival counts around each real hourly count.
3. Scatter those arrivals randomly within the hour.
4. Give each vehicle a lane, a speed and an emergency flag.

1,000,000 vehicles works out to **14.3 simulated days**. The synthetic hourly pattern
correlates with the real one at **0.987** (avenue) and **0.997** (cross streets); see
`results/dataset/real_vs_monte_carlo_demand.png`. Every synthetic vehicle keeps the
segment ID and date of the real count behind it. Full details are in **`data/README.md`**.

## The corridor model

- A one-way **northbound avenue** (3 lanes) with **5 traffic lights 250 m apart**. Each light
  has a one-way cross street (2 lanes), alternating eastbound and westbound like Manhattan.
- **1-second ticks.** A lane with a green releases one vehicle every 2 s (1,800 per hour, the
  standard saturation flow). Every phase change costs 4 s of yellow plus all-red.
- Avenue vehicles drive light to light at their own speed. A vehicle's **wait** is its total
  time queued, including time spent yielding to emergency vehicles.

**The four signal controllers compared by `run_demo.py`:**

| Controller | What it does |
|---|---|
| Fixed (baseline) | 90-second plan (54 s avenue / 28 s cross). The lights are not coordinated. This is the PDF's baseline |
| Fixed + green wave | Same plan, offset by delta_t = distance / 25 mph so a platoon rides a wave of greens |
| Adaptive (greedy only) | Greedy phases + HeapSort lanes + gap-out |
| Adaptive + green wave | Everything above, plus green-wave coordination. This is the PDF's controller |

**How the adaptive controller decides,** once per second:

1. **Emergency response.** Horizontal emergencies use the avenue's center lane at every
   intersection. Queued cars move into an adjacent lane to clear it; the emergency waits for
   the lane change to finish, then can cross on red. Intersecting traffic yields; nonconflicting
   traffic continues on green. Signals keep their normal cycle and are not preempted.
2. **Gap-out.** End a green early once its queue is empty and the 8 s minimum has been
   served, unless an announced platoon is passing through at that moment.
3. **Greedy choice at each cycle boundary.** Give the green to the approach with the larger
   *weighted queue length* = vehicles waiting x mean wait. Its length is just enough to empty
   the longest lane, from 8 s up to 60 s. A starvation guard serves anyone who has waited 90 s.
4. **Green wave.** When a light gives the avenue a green, it tells the next light "about N cars
   arrive delta_t = 250 m / 25 mph = 22 s from now". The next light adds that platoon to the
   avenue's weight, so it turns green as the platoon arrives, unless the cross street has
   waited long enough to outweigh it.
5. **HeapSort lanes.** Whenever a lane gets a green, its waiting vehicles are re-sorted by
   priority = wait so far + a 300 s emergency weight.

## Updated results

These results were regenerated with `python run_demo.py` after requiring horizontal emergency
vehicles to use the avenue's center lane, adding lane-clearance waits and red-light crossings,
and keeping signals on their normal schedule while traffic yields.
The CSVs and charts
in `results/demo/` contain the full-precision values.

**All 1,000,000 vehicles (14.3 simulated days)**

| Controller | Avg wait (s) | Avenue (s) | Cross st. (s) | 95th pct wait (s) | Avenue stops (of 5) | Emergency wait (s) | Vehicles / hour |
|---|---:|---:|---:|---:|---:|---:|---:|
| Fixed (baseline) | 50.5 | 90.9 | 26.1 | 125 | 3.91 | 5.2 | 2,915 |
| Fixed + green wave | 25.8 | 25.4 | 26.1 | 60 | 1.93 | 5.1 | 2,915 |
| Adaptive (greedy only) | 20.2 | 39.7 | 8.5 | 60 | 3.56 | 5.3 | 2,915 |
| **Adaptive + green wave** | **18.9** | 24.4 | 15.6 | **46** | 2.76 | **5.4** | 2,915 |

**Stress test: evening rush (3-7 pm) at 1.5x real demand (26,870 vehicles)**

| Controller | Avg wait (s) | Avenue (s) | Cross st. (s) | 95th pct wait (s) | Avenue stops (of 5) | Emergency wait (s) | Vehicles / hour |
|---|---:|---:|---:|---:|---:|---:|---:|
| Fixed (baseline) | 108.5 | 119.1 | 102.3 | 344 | 4.66 | 5.7 | 6,650 |
| Fixed + green wave | 87.8 | 60.9 | 103.7 | 346 | 3.63 | 5.6 | 6,657 |
| Adaptive (greedy only) | 62.0 | 116.6 | 29.8 | 182 | 4.60 | 5.5 | 6,679 |
| **Adaptive + green wave** | **53.6** | 75.3 | 40.7 | **129** | 3.71 | **5.4** | **6,682** |

**What the results say**

1. **Adaptive + green wave cuts the average wait by 63%** (50.5 s to 18.9 s).
   In the full-demand run, emergency wait ranges from 5.1 to 5.4 s across controllers.
   Lane-clearance time is included; emergencies still bypass red after cars move out of the way.
2. **Each half of the controller fixes a different problem.** The green wave helps the
   avenue: even the fixed plan's avenue wait falls from 90.9 s to 25.4 s. Greedy allocation
   helps the cross streets (26.1 s to 8.5 s) but leaves the avenue at 39.7 s. Combining them
   gives the best overall result.
3. **There's a trade-off.** Adding the green wave to the adaptive controller raises the
   cross-street wait from 8.5 s to 15.6 s, in exchange for cutting the avenue wait from
   39.7 s to 24.4 s.
4. **Throughput only differs when the road is near capacity.** A controller can only move
   the cars that show up. At 1.5x rush-hour demand, adaptive + green wave cuts the wait by
   51% and moves 0.5% more vehicles. Try `python run_demo.py --stress-scale 2.5` to explore
   behavior beyond the updated 1.5x stress test.

**Sorting preview** (`results/demo/sort_preview.csv`, 100,000 real records): HeapSort
296.3 ms, QuickSort 166.6 ms, Timsort 25.7 ms. Timings vary a little from run to run.

## Benchmark results (`run_benchmarks.py`)

The full suite took **148 s** on the build machine (Windows 11, Python 3.14). Every number
is the median of 5 randomized trials on real records from the dataset. Raw numbers are in
`results/benchmarks/benchmark_results.csv`, and the charts are `sort_runtime.png` and
`per_operation_runtime.png` in the same folder.

**Sorting n records (ms)**

| Algorithm | Input | n = 1K | 10K | 100K | 1M |
|---|---|---:|---:|---:|---:|
| HeapSort | random | 1.02 | 16.3 | 261 | 3,291 |
| HeapSort | sorted | 1.06 | 15.2 | 202 | 2,217 |
| HeapSort | reversed | 0.94 | 14.5 | 205 | 2,152 |
| QuickSort | random | 0.79 | 12.5 | 193 | 2,386 |
| QuickSort | sorted | 0.78 | 11.4 | 155 | 1,384 |
| QuickSort | reversed | 0.75 | 11.5 | 142 | 1,400 |
| Timsort | random | 0.14 | 2.55 | 52.7 | 592 |
| Timsort | sorted | 0.02 | 0.24 | 4.66 | 12.9 |
| Timsort | reversed | 0.02 | 0.24 | 4.16 | 12.5 |

**One operation on a structure already holding n items (ns per operation, random input)**

| Operation | Structure | Big-O | n = 1K | 10K | 100K | 1M | Growth exponent* |
|---|---|---|---:|---:|---:|---:|---:|
| Insert | `list.append` | O(1) | 23 | 17 | 30 | 35 | 0.06 |
| Insert | `heapq.heappush` | O(log n) | 75 | 93 | 189 | 221 | 0.07 |
| Insert | `bisect.insort` | O(n) | 348 | 1,605 | 12,431 | 115,565 | 0.97 |
| Delete | `list.pop(0)` | O(n) | 92 | 15,170 | 158,350 | 457,009 | 0.46 |
| Delete | `deque.popleft` | O(1) | 23 | 31 | 57 | 96 | 0.23 |
| Delete | `heapq.heappop` | O(log n) | 228 | 660 | 1,613 | 2,332 | 0.16 |
| Search | dict lookup | O(1) | 30 | 46 | 132 | 190 | 0.16 |
| Search | binary search | O(log n) | 123 | 195 | 369 | 693 | 0.27 |
| Search | linear scan | O(n) | 2,973 | 47,068 | 959,658 | 15,384,689 | 1.21 |

\*The slope of log(time) against log(n) from 100K to 1M. For reference: O(1) gives about
0, O(log n) about 0.08, O(n) about 1, and O(n log n) about 1.08.

**What the benchmarks show**

1. **All three sorts grow like n log n.** Their exponents are 1.05-1.10, against 1.08 in theory.
2. **Timsort's best case is O(n).** It sorts already-sorted or reversed input in 13 ms at
   1M, versus 592 ms for random input (46x faster). Random pivots keep QuickSort's sorted
   input away from its O(n^2) worst case. HeapSort does n log n work whatever the order.
   Both run faster on sorted input than on random input, probably because memory gets
   accessed in a more cache-friendly order.
3. **Timsort is 4-6x faster than our sorts on random data, mainly because it's written in
   C** and ours are pure Python. That's a constant factor: the growth rates match.
4. **Input order exposes best and worst cases.** At n = 1M, `bisect.insort` costs 326 ns
   when each new key is the largest, because the item goes at the end and only the
   O(log n) search remains. It costs 239,363 ns when each key is the smallest, because all
   1M items shift. `heappush` takes 150 ns for largest keys (no sift-up) and 423 ns for
   smallest keys (sifts all the way to the root).
5. **Real hardware bends the curves, and the report can explain why:**
   - `list.pop(0)` is O(n), but its exponent is only 0.46 from 100K to 1M. A separate check
     found the cost per item moved is constant within each size range: 1.58 ns from 10K to
     100K, and 0.45 ns from 1M to 2M. The C library switches to a faster memory-copy method
     for blocks over about 1 MB. Within each range the cost is exactly linear.
   - At 1M items, dict lookup, binary search and `deque.popleft` creep upward (exponents
     0.16-0.27 instead of about 0). 1M records no longer fit in the CPU cache, so more
     accesses wait on main memory. The same effect pushes linear scan slightly above 1 (1.21).
6. **Measuring append took care.** Python builds a list with exactly n slots, so the first
   append afterwards copies the entire list into a bigger block. The benchmark triggers that
   one-time growth outside the timer. Without that step, 1,000 timed appends at n = 1M
   averaged about 1,300 ns each. This is the "amortized" in "O(1) amortized": the big copy
   happens only once every ~n/8 appends.

**How it's timed (per the PDF):**

- `time.perf_counter_ns()` times only the operation. Building data, copying, checking and
  printing all happen outside the timer.
- Each of the 5 trials uses a fresh random sample of the 1M records, and the median is
  reported. Inputs come in random, sorted and reversed order.
- Insert, delete and search time a batch of 1,000 operations (100 for linear scan) on a
  structure already holding n items, and report the average per operation. That matches
  the PDF's per-operation Big-O column and keeps the O(n) structures practical at n = 1M.
- Search uses random order only, since the order of the list can't change what one lookup
  costs.
- After every run, each sort's output is checked against Python's `sorted()`, outside the
  timer.

## Assumptions and simplifications (be ready to defend these)

- **Demand is real; the geometry is modelled.** The city counted scattered points along each
  avenue, not consecutive blocks, so the corridor (5 lights, 250 m apart, 3 + 2 lanes) is a
  model whose traffic matches real 3rd Avenue counts. It doesn't copy one specific stretch.
- **Speeds, lane shares and the 0.2% emergency rate are assumptions.** They're listed in
  `data/README.md` and set in `corridor/config.py`.
- **No turning traffic, no acceleration, unlimited queue space** (no spill-back into the
  previous intersection).
- **Emergency yielding is simplified.** Horizontal emergencies use the avenue's center lane
  from each intersection to the next. Queued cars in that lane move to a neighboring lane;
  cars already in transit on that lane move aside as well. The emergency waits for those lane
  changes before moving through; intersecting traffic holds while nonconflicting traffic
  follows its green. Signals keep their normal state. Cross-street emergencies keep their
  assigned lane.
- **1-second ticks:** each wait can include up to 1 s of rounding. That's the same for every
  controller.
- **Timsort runs in C, while our HeapSort and QuickSort are pure Python.** Compare growth
  rates (the slopes), not raw speed.
- **The fixed baseline's offsets are arbitrary on purpose**, so its lights are uncoordinated.
  Its 54 / 28 s split matches the avenue-to-cross-street demand ratio.

## Things to decide together

- Present the core demo only, or the core demo plus the full benchmark suite?
- Keep "Fixed + green wave" as a second baseline? It separates what *coordination* buys
  from what *adaptivity* buys (results point 2).
- Try to fix the over-capacity behaviour (results point 5)?
- Use the visualizer live in the presentation, and which scenario?

AI disclosure: the dataset pipeline and the code in this folder were generated with Claude
(Anthropic) at the team's request.
