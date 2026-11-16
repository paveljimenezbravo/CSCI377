"""
FULL BENCHMARK SUITE: the "Data Structures & Operations Benchmark" table in the PDF.

    insert   list.append  vs heapq.heappush vs bisect.insort
    delete   list.pop(0)  vs deque.popleft  vs heapq.heappop
    search   dict lookup  vs binary search  vs linear scan
    sort     HeapSort     vs QuickSort      vs Timsort

on n = 1,000 / 10,000 / 100,000 / 1,000,000 real records from the Monte Carlo
dataset, 5 randomized trials each, random / sorted / reversed input, median kept.
Results go to results/benchmarks/: a CSV of every median, a CSV of measured
growth exponents (the empirical Big-O check), and two charts.

Run from the project folder:
    python run_benchmarks.py                 full suite (about 2.5 minutes on the build machine,
                                             mostly the pure-Python HeapSort / QuickSort on 1M records)
    python run_benchmarks.py --quick         n up to 100,000 and 3 trials (under a minute)
    python run_benchmarks.py --only sort     just one or more operations
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))   # so it runs from any folder

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from corridor import benchmarks, config, plotting  # noqa: E402


def growth_exponents(results):
    """Slope of log(time) vs log(n) between the two largest sizes, per structure and order.

    Rough guide: O(1) -> about 0, O(log n) -> slightly above 0,
                 O(n) -> about 1, O(n log n) -> slightly above 1.
    """
    rows = []
    for (operation, structure, order), group in results.groupby(
            ["operation", "structure", "order"], sort=False):
        group = group.sort_values("n")
        if len(group) < 2:
            continue
        (n1, t1), (n2, t2) = group[["n", "median"]].iloc[-2:].to_numpy()
        rows.append({"operation": operation, "structure": structure, "order": order,
                     "big_o": group["big_o"].iloc[0], "from_n": int(n1), "to_n": int(n2),
                     "growth_exponent": round(float(np.log(t2 / t1) / np.log(n2 / n1)), 3)})
    return pd.DataFrame(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--quick", action="store_true", help="n up to 100,000 and 3 trials")
    parser.add_argument("--only", nargs="+", choices=list(benchmarks.OPERATIONS),
                        default=list(benchmarks.OPERATIONS), help="operations to run")
    parser.add_argument("--trials", type=int, default=None, help="override the trial count")
    args = parser.parse_args()
    if not config.VEHICLES_CSV.exists():
        sys.exit(f"Missing {config.VEHICLES_CSV}\nRun  python build_dataset.py  first.")
    sizes = tuple(s for s in config.BENCH_SIZES if s <= 10**5) if args.quick else config.BENCH_SIZES
    trials = args.trials or (3 if args.quick else config.BENCH_TRIALS)
    started = time.perf_counter()

    print("Loading records from the Monte Carlo dataset...")
    frame = pd.read_csv(config.VEHICLES_CSV, usecols=["vehicle_id", "sim_time_s", "is_emergency"])
    records = benchmarks.priority_records(frame)
    print(f"{len(records):,} records | sizes {', '.join(f'{s:,}' for s in sizes)} | "
          f"{trials} trials | orders: {', '.join(config.BENCH_ORDERS)}\n")

    rows = benchmarks.run_benchmarks(records, sizes=sizes, trials=trials, operations=args.only)
    results = pd.DataFrame(rows)
    growth = growth_exponents(results)

    out = config.RESULTS_DIR / "benchmarks"
    out.mkdir(parents=True, exist_ok=True)
    suffix = "_quick" if args.quick else ""
    saved = [out / f"benchmark_results{suffix}.csv", out / f"growth_exponents{suffix}.csv"]
    results.to_csv(saved[0], index=False)
    growth.to_csv(saved[1], index=False)
    if (results["operation"] == "sort").any():
        saved.append(plotting.plot_sort_benchmark(results, out / f"sort_runtime{suffix}.png"))
    if (results["operation"] != "sort").any():
        saved.append(plotting.plot_per_operation(results, out / f"per_operation_runtime{suffix}.png"))

    print("\nMeasured growth exponents (random input) - compare with the Big-O column:")
    shown = growth[growth["order"] == "random"]
    for row in shown.itertuples(index=False):
        print(f"  {row.operation:<6} {row.structure:<15} {row.big_o:<11} "
              f"n {row.from_n:,} -> {row.to_n:,}: exponent {row.growth_exponent:+.2f}")
    print(f"\nDone in {time.perf_counter() - started:.0f} s. Saved:")
    for path in saved:
        print(f"  {path.relative_to(config.PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
