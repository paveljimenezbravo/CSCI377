"""
VISUALIZER: normal fixed-timing lights vs the adaptive corridor, per sorting algorithm.

  1. take three 30-minute windows of traffic
         Evening rush     real weekday demand, 5:00-5:30 pm (the busiest half hour in the dataset)
         Rush hour x1.5   the run_demo.py stress test, 5:00-5:30 pm
         Late night       real weekday demand, 2:00-2:30 am
  2. run the fixed-timing baseline (normal lights, first come first served) and the
     adaptive greedy controller with HeapSort and QuickSort, on the same vehicles.
     Adaptive runs include the illustrative per-operation delay configured in
     corridor/config.py. Queue joins, releases, and signal changes are recorded
     in corridor/trace.py. Emergency vehicles are left out of the visualizer's
     traffic; run_demo.py still includes them.
  3. write visualizer/trace.js and open visualizer/index.html in the browser

The page only replays these recordings, so what you watch is exactly the
simulation that produced the numbers in run_demo.py. It needs no internet
connection and no server: the two files in visualizer/ are the whole thing.

Run from the project folder:
    python run_visualizer.py              build the recordings and open the page
    python run_visualizer.py --no-open    build only (open visualizer/index.html yourself)
"""
import argparse
import json
import sys
import time
import webbrowser
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))   # so it runs from any folder

import pandas as pd  # noqa: E402

from corridor import config, monte_carlo, simulation, trace  # noqa: E402

OUT_DIR = config.PROJECT_ROOT / "visualizer"
TRACE_JS = OUT_DIR / "trace.js"
PAGE = OUT_DIR / "index.html"
WINDOW_S = 30 * 60
LOOKAHEAD_S = 300     # arrivals just after the window still affect adaptive queue-based timing

# (id, title, what it shows, day in vehicles_1M.csv or None for the stress test, start hour)
SCENARIOS = (
    ("rush", "Evening rush", "Real weekday demand. The busiest half hour in the dataset.", 9, 17),
    ("stress", "Rush hour x1.5", "The stress test from run_demo.py: the evening rush at "
     "1.5x real demand, close to the corridor's capacity.", None, 17),
    ("night", "Late night", "Real weekday demand with light traffic. Watch the cross streets: "
     "fixed lights make single cars wait out the cycle, adaptive lights serve them on demand.", 8, 2),
)


def day_label(day):
    d = date.fromisoformat(config.MC_START_DATE) + timedelta(days=day)
    return f"{d:%a}, {d:%b} {d.day}, {d.year} (simulated calendar)"


def scenario_vehicles(data, day, hour, stress_scale):
    """(vehicles, simulation start, window start, label) for one scenario."""
    if day is None:
        rush = monte_carlo.generate_window(15, 19, demand_scale=stress_scale,
                                           seed=config.MC_SEED + 1)
        return rush, 15 * 3600, hour * 3600, f"A weekday evening at {stress_scale:g}x demand"
    day_start = day * 86400
    window_start = day_start + hour * 3600
    keep = (data["sim_time_s"] >= day_start) & \
           (data["sim_time_s"] < window_start + WINDOW_S + LOOKAHEAD_S)
    # Simulate from midnight, like run_demo.py does, so the lights are in the same state.
    return data[keep].reset_index(drop=True), day_start, window_start, day_label(day)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--no-open", action="store_true", help="don't open the browser")
    parser.add_argument("--stress-scale", type=float, default=1.5,
                        help="demand multiplier for the stress scenario (default 1.5)")
    args = parser.parse_args()
    if not config.VEHICLES_CSV.exists():
        sys.exit(f"Missing {config.VEHICLES_CSV}\nRun  python build_dataset.py  first.")
    started = time.perf_counter()

    print("Loading the Monte Carlo dataset...")
    data = pd.read_csv(config.VEHICLES_CSV, usecols=simulation.SIM_COLUMNS)
    scenarios = []
    for sid, title, description, day, hour in SCENARIOS:
        vehicles, sim_start, window_start, label = scenario_vehicles(data, day, hour,
                                                                     args.stress_scale)
        vehicles = vehicles[~vehicles["is_emergency"].astype(bool)].reset_index(drop=True)
        print(f"{title}: {label}, {hour}:00 + 30 min")
        runs = trace.run_scenario(vehicles, window_start, window_start + WINDOW_S, sim_start,
                                  log=print)
        for name, run in runs.items():
            s = run["summary"]
            print(f"      {name:<10} sorting {s['sorting_time_ms']:>7.1f} ms; "
                  f"average wait {s['avg_wait_s']:>6.1f} s; "
                  f"{s['arrivals']:,} arrivals, "
                  f"{s['completed_arrivals']:,} completed")
        scenarios.append({"id": sid, "title": title, "description": description,
                          "day_label": label, "clock_start_s": hour * 3600,
                          "duration_s": WINDOW_S, "runs": runs})

    payload = {"generated_by": "run_visualizer.py", "seed": config.MC_SEED,
               "geometry": trace.geometry(), "baseline": trace.BASELINE_RUN,
               "sorting_algorithms": list(trace.VISUALIZER_SORTS),
               "scenarios": scenarios}
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with open(TRACE_JS, "w", encoding="utf-8") as handle:
        handle.write("// Generated by run_visualizer.py from the corridor simulation. "
                     "Do not edit by hand.\n")
        handle.write("window.CORRIDOR_TRACE = ")
        json.dump(payload, handle, separators=(",", ":"))
        handle.write(";\n")
    size_mb = TRACE_JS.stat().st_size / 1e6
    print(f"\nDone in {time.perf_counter() - started:.0f} s. Saved "
          f"{TRACE_JS.relative_to(config.PROJECT_ROOT)} ({size_mb:.1f} MB)")
    if not PAGE.exists():
        sys.exit(f"Missing {PAGE.relative_to(config.PROJECT_ROOT)}: the page itself is not generated.")
    print(f"Page: {PAGE}")
    if not args.no_open:
        webbrowser.open(PAGE.as_uri())


if __name__ == "__main__":
    main()
