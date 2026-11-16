"""
CORE DEMO: the corridor simulation from the project PDF, start to finish.

  1. load the Monte Carlo dataset (data/monte_carlo/vehicles_1M.csv)
  2. run every vehicle (1,000,000 = about two simulated weeks) through four controllers:
         Fixed (baseline)        90-second plan, lights not coordinated   <- the PDF's baseline
         Fixed + green wave      same plan, offsets = distance / 25 mph
         Adaptive (greedy only)  greedy phases + HeapSort lanes + emergency preemption
         Adaptive + green wave   all of the above + green-wave offsets     <- the PDF's controller
  3. stress test: the evening rush (3-7 pm) at 1.5x real demand
  4. sort real dataset records by priority: HeapSort vs QuickSort vs Timsort
     (a preview - run_benchmarks.py is the full benchmark suite)
  5. save tables and charts in results/demo/

Run from the project folder:
    python run_demo.py              full dataset, about a minute
    python run_demo.py --day 0      one simulated day only (0 = Monday ... 6 = Sunday)
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))   # so it runs from any folder

import pandas as pd  # noqa: E402

from corridor import config, monte_carlo, plotting, simulation  # noqa: E402
from corridor.benchmarks import benchmark, priority_records  # noqa: E402
from corridor.sorting import heapsort, quicksort, timsort  # noqa: E402

OUT = config.RESULTS_DIR / "demo"
DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
TABLE = [  # (metric, column header, format)
    ("avg_wait_s", "avg wait s", "{:.1f}"),
    ("avg_wait_avenue_s", "avenue s", "{:.1f}"),
    ("avg_wait_cross_s", "cross st s", "{:.1f}"),
    ("p95_wait_s", "p95 wait s", "{:.0f}"),
    ("avg_stops_avenue", "avenue stops", "{:.2f}"),
    ("emergency_avg_wait_s", "emergency s", "{:.1f}"),
    ("throughput_vph", "veh/hour", "{:,.0f}"),
    ("max_queue", "max queue", "{:,}"),
]


def print_table(results):
    print(f"      {'controller':<24}" + "".join(f"{header:>13}" for _, header, _ in TABLE))
    for result in results:
        cells = "".join(f"{fmt.format(result.metrics[key]):>13}" for key, _, fmt in TABLE)
        print(f"      {result.controller:<24}{cells}")


def run_every_controller(vehicles):
    results = []
    for name in simulation.CONTROLLERS:
        result = simulation.run_corridor(vehicles, name)
        print(f"      {name:<24} simulated in {result.metrics['runtime_s']:.1f} s")
        results.append(result)
    return results


def percent_change(results, key):
    """Adaptive + green wave (last) vs Fixed baseline (first), in percent."""
    base, adaptive = results[0].metrics[key], results[-1].metrics[key]
    return (adaptive - base) / base * 100 if base else float("nan")


def summary_rows(scenario, results):
    return [{"scenario": scenario, "controller": r.controller, **r.metrics} for r in results]


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--day", type=int, default=None,
                        help="simulate one day only (0 = Monday, the first simulated day)")
    parser.add_argument("--stress-scale", type=float, default=1.5,
                        help="demand multiplier for the rush-hour stress test (default 1.5)")
    parser.add_argument("--csv", type=Path, default=config.VEHICLES_CSV,
                        help="Monte Carlo vehicles CSV")
    args = parser.parse_args()
    if not args.csv.exists():
        sys.exit(f"Missing {args.csv}\nRun  python build_dataset.py  first.")
    started = time.perf_counter()

    print("[1/4] Load the Monte Carlo dataset")
    data = pd.read_csv(args.csv, usecols=simulation.SIM_COLUMNS)
    if args.day is None:
        vehicles = data
        scenario = "All simulated days"
        print(f"      {len(vehicles):,} vehicles over {data['sim_time_s'].iloc[-1] / 86400:.1f} "
              f"simulated days, {vehicles['is_emergency'].sum():,} emergency vehicles")
    else:
        day_start = args.day * 86400
        in_day = (data["sim_time_s"] >= day_start) & (data["sim_time_s"] < day_start + 86400)
        vehicles = data[in_day].reset_index(drop=True)
        scenario = f"Day {args.day} ({DAY_NAMES[args.day % 7]})"
        print(f"      {scenario}: {len(vehicles):,} vehicles, "
              f"{vehicles['is_emergency'].sum():,} emergency vehicles")
        if vehicles.empty:
            sys.exit("      That day has no vehicles in this file.")

    print("[2/4] Simulate the corridor under each controller")
    normal = run_every_controller(vehicles)
    print_table(normal)
    print(f"      Adaptive + green wave vs fixed baseline: average wait "
          f"{percent_change(normal, 'avg_wait_s'):+.0f}%, emergency-vehicle wait "
          f"{percent_change(normal, 'emergency_avg_wait_s'):+.0f}%")

    print(f"[3/4] Stress test: evening rush (3-7 pm) at {args.stress_scale:g}x real demand")
    rush = monte_carlo.generate_window(15, 19, demand_scale=args.stress_scale,
                                       seed=config.MC_SEED + 1)
    print(f"      {len(rush):,} vehicles in 4 hours (generated fresh by the Monte Carlo generator)")
    stressed = run_every_controller(rush)
    print_table(stressed)
    print(f"      Adaptive + green wave vs fixed baseline: average wait "
          f"{percent_change(stressed, 'avg_wait_s'):+.0f}%, throughput "
          f"{percent_change(stressed, 'throughput_vph'):+.1f}%")

    print("[4/4] Sort real records by priority (wait so far + emergency weight)")
    sort_rows = []
    for n in (10_000, 100_000):
        records = priority_records(data.sample(n, random_state=config.BENCH_SEED))
        for name, fn in (("HeapSort", heapsort), ("QuickSort", quicksort), ("Timsort", timsort)):
            ms = benchmark(fn, records, runs=3)
            sort_rows.append({"n": n, "algorithm": name, "median_ms": round(ms, 3)})
            print(f"      {name:<10} n={n:>9,} {ms:10.2f} ms")

    OUT.mkdir(parents=True, exist_ok=True)
    stress_name = f"Rush hour x{args.stress_scale:g}"
    summary = pd.DataFrame(summary_rows(scenario, normal) + summary_rows(stress_name, stressed))
    summary.to_csv(OUT / "simulation_summary.csv", index=False)
    waits = pd.concat([simulation.wait_by_hour(r) for r in normal], ignore_index=True)
    waits.to_csv(OUT / "wait_by_hour.csv", index=False)
    pd.DataFrame(sort_rows).to_csv(OUT / "sort_preview.csv", index=False)
    suffix = " (average over all simulated days)" if args.day is None else f" ({scenario})"
    charts = [plotting.plot_wait_by_hour(waits, OUT / "wait_by_hour.png", suffix),
              plotting.plot_controller_comparison(summary, OUT / "controller_comparison.png")]

    print(f"\nDone in {time.perf_counter() - started:.0f} s. Saved:")
    for path in [OUT / "simulation_summary.csv", OUT / "wait_by_hour.csv",
                 OUT / "sort_preview.csv", *charts]:
        print(f"  {path.relative_to(config.PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
