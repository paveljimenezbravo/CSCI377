"""
Dataset step 3: the Monte Carlo vehicle generator.

The NYC counts say HOW MANY vehicles passed a street segment in each hour.
The project needs individual vehicles. Monte Carlo sampling bridges the gap:

  1. For each simulated day and each corridor entry point, pick one real
     counted day at random (a bootstrap draw) from the matching pool:
         main street  = Manhattan 3rd Avenue, northbound
         cross street = Manhattan numbered cross streets (eastbound / westbound)
     Simulated weekdays draw from real weekdays, weekends from real weekends.
  2. For every hour, draw the number of arrivals from a Poisson distribution
     whose mean is that real hourly count. Real rush hours stay rush hours,
     but no two simulated days are identical.
  3. Spread those arrivals uniformly at random inside the hour. Steps 2 + 3
     together form a Poisson arrival process, the textbook model for traffic.
  4. Give each vehicle a lane, a cruising speed and an emergency flag drawn
     from the distributions in config.py.

Every vehicle keeps the segment ID and date of the real count that set its
arrival rate, so each synthetic record traces back to a real DOT measurement.
"""
from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import config
from .data_pipeline import HOUR_COLS

REGIMES = ("off_peak", "am_peak", "midday", "pm_peak", "evening", "weekend")
# Regime for each hour of the day (list index = hour).
WEEKDAY_REGIME = (["off_peak"] * 6 + ["am_peak"] * 4 + ["midday"] * 5
                  + ["pm_peak"] * 4 + ["evening"] * 3 + ["off_peak"] * 2)
WEEKEND_REGIME = ["off_peak"] * 8 + ["weekend"] * 14 + ["off_peak"] * 2

VEHICLE_COLUMNS = ["vehicle_id", "arrival_time", "sim_time_s", "intersection_id", "approach",
                   "direction", "lane", "velocity_mph", "is_emergency", "regime",
                   "source_segment_id", "source_date"]


# ---------------------------------------------------------------------------
# Calibration: which real counted days feed the generator
# ---------------------------------------------------------------------------
def _street_number(names, sides="EAST|WEST"):
    """'EAST 46 STREET' -> 46.0; any other name -> NaN."""
    found = names.str.extract(rf"^(?:{sides}) (\d+) STREET$", expand=False)
    return pd.to_numeric(found, errors="coerce")


def build_calibration_pools(clean):
    """Pick the real counted days the generator samples from (one row per real day).

    Only complete, non-duplicated days up to CALIBRATION_LAST_YEAR are used.
    """
    usable = clean[(clean["is_complete_day"] == 1) & (clean["duplicate_key"] == 0)
                   & (clean["year"] <= config.CALIBRATION_LAST_YEAR)]

    # Main street: 3rd Avenue northbound on a Manhattan block (between E 1 St and E 128 St).
    limit = config.MAIN_MAX_CROSS_STREET
    manhattan_block = (_street_number(usable["from_street"], "EAST").between(1, limit)
                       | _street_number(usable["to_street"], "EAST").between(1, limit))
    main = usable[(usable["roadway_name"] == config.MAIN_ROAD)
                  & (usable["direction"] == "NB") & manhattan_block]

    # Cross streets: EAST/WEST 1-125 STREET counted eastbound or westbound.
    number = _street_number(usable["roadway_name"])
    cross = usable[number.between(1, config.CROSS_MAX_STREET)
                   & usable["direction"].isin(["EB", "WB"])]

    pools = pd.concat([main.assign(role="main"), cross.assign(role="cross")], ignore_index=True)
    keep = ["role", "segment_id", "roadway_name", "from_street", "to_street", "direction",
            "date", "day_of_week", "is_weekend", *HOUR_COLS, "daily_total"]
    return pools[keep]


def load_calibration(path=None):
    """Read the calibration pools that build_dataset.py saved in data/real/."""
    return pd.read_csv(path or config.CALIBRATION_CSV)


class _Pool:
    """The real counted days for one role (main / cross) and one day type."""

    def __init__(self, frame, label):
        if frame.empty:
            raise ValueError(f"No calibration days for {label}; see build_calibration_pools()")
        self.rates = frame[HOUR_COLS].to_numpy(dtype=float)   # vehicles per hour, shape (days, 24)
        self.segment_ids = frame["segment_id"].to_numpy()
        self.dates = frame["date"].to_numpy()


def _pools_by_type(pools):
    return {(role, weekend): _Pool(pools[(pools["role"] == role) & (pools["is_weekend"] == weekend)],
                                   f"{role} / {'weekend' if weekend else 'weekday'}")
            for role in ("main", "cross") for weekend in (0, 1)}


# ---------------------------------------------------------------------------
# The generator
# ---------------------------------------------------------------------------
def entry_points():
    """Where vehicles enter: the avenue at intersection 0, plus every cross street.

    Returns (intersection, approach, direction, number of lanes, lane weights) tuples.
    """
    points = [(0, "main", "NB", config.MAIN_LANES, config.MAIN_LANE_WEIGHTS)]
    for k, direction in enumerate(config.CROSS_DIRECTIONS):
        points.append((k, "cross", direction, config.CROSS_LANES, config.CROSS_LANE_WEIGHTS))
    return points


def _simulate_day(day_index, weekend, rng, pools, demand_scale, hour_mask):
    """Steps 1-3 (plus the lane draw) for every entry point on one simulated day."""
    parts = []
    for intersection, approach, direction, n_lanes, lane_weights in entry_points():
        pool = pools[(approach, int(weekend))]
        pick = rng.integers(len(pool.rates))                       # step 1: bootstrap a real day
        rates = pool.rates[pick] * demand_scale
        if hour_mask is not None:
            rates = np.where(hour_mask, rates, 0.0)
        counts = rng.poisson(rates)                                # step 2: Poisson count per hour
        n = int(counts.sum())
        hour = np.repeat(np.arange(24), counts)
        seconds = day_index * 86400 + hour * 3600 + rng.uniform(0.0, 3600.0, n)   # step 3
        parts.append({
            "sim_time_s": seconds,
            "hour": hour,
            "weekend": np.full(n, weekend, dtype=bool),
            "intersection_id": np.full(n, intersection),
            "approach": np.full(n, approach, dtype=object),
            "direction": np.full(n, direction, dtype=object),
            "lane": rng.choice(n_lanes, size=n, p=lane_weights) + 1,
            "source_segment_id": np.full(n, pool.segment_ids[pick]),
            "source_date": np.full(n, pool.dates[pick], dtype=object),
        })
    return {key: np.concatenate([p[key] for p in parts]) for key in parts[0]}


def _finish(arrays, n, rng, start_date, with_timestamps):
    """Sort by arrival, keep the first n, then add IDs and the step-4 attributes."""
    order = np.argsort(arrays["sim_time_s"], kind="stable")
    if n is not None:
        order = order[:n]
    a = {key: values[order] for key, values in arrays.items()}
    count = len(order)

    regime = np.where(a["weekend"], np.array(WEEKEND_REGIME, dtype=object)[a["hour"]],
                      np.array(WEEKDAY_REGIME, dtype=object)[a["hour"]])
    emergency = rng.random(count) < config.EMERGENCY_RATE                       # step 4
    codes = pd.Categorical(regime, categories=REGIMES).codes
    mean = np.array([config.SPEED_BY_REGIME[r][0] for r in REGIMES])[codes]
    spread = np.array([config.SPEED_BY_REGIME[r][1] for r in REGIMES])[codes]
    speed = rng.normal(mean, spread)
    speed[emergency] = rng.normal(*config.EMERGENCY_SPEED, size=int(emergency.sum()))
    speed = np.clip(speed, *config.SPEED_RANGE_MPH).round(1)

    vehicles = pd.DataFrame({
        "vehicle_id": np.arange(1, count + 1),
        "sim_time_s": a["sim_time_s"].round(3),
        "intersection_id": a["intersection_id"],
        "approach": a["approach"],
        "direction": a["direction"],
        "lane": a["lane"],
        "velocity_mph": speed,
        "is_emergency": emergency.astype(int),
        "regime": regime,
        "source_segment_id": a["source_segment_id"],
        "source_date": a["source_date"],
    })
    if with_timestamps:
        millis = (vehicles["sim_time_s"] * 1000).round().astype("int64")
        stamps = pd.Timestamp(start_date) + pd.to_timedelta(millis, unit="ms")
        vehicles.insert(1, "arrival_time", stamps.dt.strftime("%Y-%m-%d %H:%M:%S.%f").str[:-3])
    return vehicles


def generate_vehicles(n=config.MC_N_VEHICLES, seed=config.MC_SEED, demand_scale=1.0,
                      pools=None, start_date=config.MC_START_DATE, with_timestamps=True):
    """Monte Carlo-generate exactly n vehicles: the first n arrivals of a simulated calendar.

    Same seed -> same vehicles, so data/monte_carlo/vehicles_1M.csv can always be rebuilt.
    """
    if n < 1:
        raise ValueError("n must be at least 1")
    by_type = _pools_by_type(pools if pools is not None else load_calibration())
    rng = np.random.default_rng(seed)
    first_day = date.fromisoformat(start_date)
    days, total = [], 0
    while total < n:
        weekend = (first_day + timedelta(days=len(days))).weekday() >= 5
        arrays = _simulate_day(len(days), weekend, rng, by_type, demand_scale, None)
        days.append(arrays)
        total += len(arrays["sim_time_s"])
    merged = {key: np.concatenate([d[key] for d in days]) for key in days[0]}
    return _finish(merged, n, rng, start_date, with_timestamps)


def generate_window(start_hour, end_hour, demand_scale=1.0, seed=config.MC_SEED,
                    pools=None, start_date=config.MC_START_DATE):
    """Every vehicle on one simulated weekday between start_hour and end_hour.

    Used for scenario tests, e.g. the evening rush at 1.5x real demand.
    """
    by_type = _pools_by_type(pools if pools is not None else load_calibration())
    rng = np.random.default_rng(seed)
    hours = np.arange(24)
    mask = (hours >= start_hour) & (hours < end_hour)
    arrays = _simulate_day(0, False, rng, by_type, demand_scale, mask)
    return _finish(arrays, None, rng, start_date, with_timestamps=True)


# ---------------------------------------------------------------------------
# Validation: does the synthetic data look like the real data?
# ---------------------------------------------------------------------------
def hourly_comparison(vehicles, pools, start_date=config.MC_START_DATE):
    """Weekday vehicles per hour at one entry point: real counts vs Monte Carlo output.

    real_*  = average of the calibration pool (what the generator samples from)
    sim_*   = Monte Carlo arrivals per entry point, averaged over full simulated weekdays
    Returns (DataFrame with one row per hour, number of simulated weekdays used).
    """
    real = pools[pools["is_weekend"] == 0].groupby("role")[HOUR_COLS].mean()
    day = (vehicles["sim_time_s"] // 86400).astype(int)
    weekday = ((date.fromisoformat(start_date).weekday() + day) % 7) < 5
    full_day = day < day.max()                     # the last day is cut off at exactly n vehicles
    sim = vehicles[weekday & full_day]
    n_days = int(day[weekday & full_day].nunique())
    hour = (sim["sim_time_s"] // 3600 % 24).astype(int)
    per_hour = sim.groupby([sim["approach"], hour]).size().unstack(fill_value=0)
    entries = {"main": 1, "cross": config.N_INTERSECTIONS}
    rows = []
    for h in range(24):
        rows.append({
            "hour": h,
            "real_main": real.loc["main", HOUR_COLS[h]],
            "sim_main": per_hour.loc["main"].get(h, 0) / max(n_days, 1) / entries["main"],
            "real_cross": real.loc["cross", HOUR_COLS[h]],
            "sim_cross": per_hour.loc["cross"].get(h, 0) / max(n_days, 1) / entries["cross"],
        })
    return pd.DataFrame(rows), n_days


def _md_table(frame):
    head = "| " + " | ".join(map(str, frame.columns)) + " |"
    rule = "|" + "|".join("---:" for _ in frame.columns) + "|"
    body = ["| " + " | ".join(map(str, row)) + " |" for row in frame.itertuples(index=False)]
    return "\n".join([head, rule, *body])


def generation_report(vehicles, pools, seed):
    """Markdown summary of a generated dataset, including the real-vs-synthetic check."""
    comparison, n_days = hourly_comparison(vehicles, pools)
    corr_main = np.corrcoef(comparison["real_main"], comparison["sim_main"])[0, 1]
    corr_cross = np.corrcoef(comparison["real_cross"], comparison["sim_cross"])[0, 1]
    pool_days = pools.groupby(["role", "is_weekend"]).size()
    emergencies = int(vehicles["is_emergency"].sum())

    entry = (vehicles.groupby(["intersection_id", "approach", "direction"]).size()
             .rename("vehicles").reset_index())
    entry["vehicles"] = entry["vehicles"].map("{:,}".format)

    regimes = vehicles.groupby("regime").agg(vehicles=("vehicle_id", "size"),
                                             mean_speed_mph=("velocity_mph", "mean"))
    regimes = regimes.reindex([r for r in REGIMES if r in regimes.index]).reset_index()
    regimes["share"] = (regimes["vehicles"] / len(vehicles)).map("{:.1%}".format)
    regimes["vehicles"] = regimes["vehicles"].map("{:,}".format)
    regimes["mean_speed_mph"] = regimes["mean_speed_mph"].map("{:.1f}".format)

    table = comparison.copy()
    for col in ("real_main", "sim_main", "real_cross", "sim_cross"):
        table[col] = table[col].map("{:,.0f}".format)
    table["hour"] = table["hour"].map("{:02d}:00".format)

    lines = [
        "# Monte Carlo generation report",
        "",
        "Written automatically by `build_dataset.py`; re-running the build rewrites it.",
        "",
        f"- Vehicles: **{len(vehicles):,}** (random seed {seed})",
        f"- Simulated time span: {vehicles['arrival_time'].iloc[0]} to "
        f"{vehicles['arrival_time'].iloc[-1]} ({vehicles['sim_time_s'].iloc[-1] / 86400:.1f} days)",
        f"- Emergency vehicles: {emergencies:,} ({emergencies / len(vehicles):.2%})",
        f"- Real days sampled from: 3rd Avenue {pool_days.get(('main', 0), 0)} weekdays + "
        f"{pool_days.get(('main', 1), 0)} weekend days; cross streets "
        f"{pool_days.get(('cross', 0), 0)} weekdays + {pool_days.get(('cross', 1), 0)} weekend days",
        "",
        "## Vehicles per entry point",
        "",
        _md_table(entry),
        "",
        "## Traffic regimes",
        "",
        _md_table(regimes[["regime", "vehicles", "share", "mean_speed_mph"]]),
        "",
        "## Real vs Monte Carlo demand",
        "",
        f"Average weekday vehicles per hour at one entry point, over {n_days} full simulated weekdays.",
        f"Correlation with the real hourly pattern: avenue **{corr_main:.3f}**, "
        f"cross streets **{corr_cross:.3f}**. Daily totals: avenue {comparison['real_main'].sum():,.0f} real vs "
        f"{comparison['sim_main'].sum():,.0f} simulated; cross street {comparison['real_cross'].sum():,.0f} real vs "
        f"{comparison['sim_cross'].sum():,.0f} simulated.",
        "",
        _md_table(table),
        "",
    ]
    return "\n".join(lines)
