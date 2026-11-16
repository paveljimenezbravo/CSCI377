"""
Build the whole dataset in one go.

    1. download  NYC DOT "Traffic Volume Counts (Historical)"   -> data/raw/
    2. clean     the real counts (+ calibration profiles)        -> data/real/
    3. generate  1,000,000 Monte Carlo vehicles                  -> data/monte_carlo/

Run from the project folder:
    python build_dataset.py              full build (about a minute)
    python build_dataset.py --n 50000    smaller file for quick experiments

The generator is seeded, so re-running produces the exact same vehicles_1M.csv.
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))   # so it runs from any folder

from corridor import config, data_pipeline, monte_carlo, plotting  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--n", type=int, default=config.MC_N_VEHICLES, help="vehicles to generate")
    parser.add_argument("--seed", type=int, default=config.MC_SEED, help="random seed")
    parser.add_argument("--force-download", action="store_true", help="download the raw CSV again")
    args = parser.parse_args()
    started = time.perf_counter()

    print("[1/3] Download the NYC DOT traffic counts")
    raw_path = data_pipeline.download_raw(force=args.force_download)
    print(f"      {raw_path.relative_to(config.PROJECT_ROOT)}  ({raw_path.stat().st_size / 1e6:.1f} MB)")

    print("[2/3] Clean the real counts")
    clean, summary = data_pipeline.clean_counts(raw_path)
    config.REAL_DIR.mkdir(parents=True, exist_ok=True)
    clean.to_csv(config.CLEAN_CSV, index=False)
    config.CLEANING_SUMMARY.write_text(
        "".join(f"{key}: {value}\n" for key, value in summary.items()), encoding="utf-8")
    for key, value in summary.items():
        shown = f"{value:,}" if isinstance(value, int) else value
        print(f"      {key.replace('_', ' '):<36} {shown}")
    pools = monte_carlo.build_calibration_pools(clean)
    pools.to_csv(config.CALIBRATION_CSV, index=False)
    days = pools.groupby(["role", "is_weekend"]).size()
    print(f"      calibration days: 3rd Ave {days.get(('main', 0), 0)} weekdays + "
          f"{days.get(('main', 1), 0)} weekend days | cross streets "
          f"{days.get(('cross', 0), 0)} weekdays + {days.get(('cross', 1), 0)} weekend days")

    print(f"[3/3] Monte Carlo: generate {args.n:,} vehicles (seed {args.seed})")
    vehicles = monte_carlo.generate_vehicles(args.n, seed=args.seed, pools=pools)
    default_size = args.n == config.MC_N_VEHICLES
    out_csv = config.VEHICLES_CSV if default_size else config.MC_DIR / f"vehicles_{args.n}.csv"
    out_report = config.GENERATION_REPORT if default_size else \
        config.MC_DIR / f"generation_report_{args.n}.md"
    config.MC_DIR.mkdir(parents=True, exist_ok=True)
    vehicles.to_csv(out_csv, index=False)
    out_report.write_text(monte_carlo.generation_report(vehicles, pools, args.seed), encoding="utf-8")
    comparison, _ = monte_carlo.hourly_comparison(vehicles, pools)
    chart = plotting.plot_dataset_validation(
        comparison, config.RESULTS_DIR / "dataset" / "real_vs_monte_carlo_demand.png")

    print("\nDone in {:.0f} s. Files:".format(time.perf_counter() - started))
    for path in (config.CLEAN_CSV, config.CLEANING_SUMMARY, config.CALIBRATION_CSV,
                 out_csv, out_report, chart):
        print(f"  {path.relative_to(config.PROJECT_ROOT)}  ({path.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
