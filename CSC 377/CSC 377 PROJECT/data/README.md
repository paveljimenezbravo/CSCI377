# Data

Three folders, one per stage. `python build_dataset.py` rebuilds all of them.

| Folder | Contents | Rows | Built by |
|---|---|---:|---|
| `raw/` | The original NYC DOT download, never edited | 42,756 | step 1 (download) |
| `real/` | The cleaned real counts + the real days the generator samples from | 42,746 | step 2 (clean) |
| `monte_carlo/` | 1,000,000 simulated vehicles + an auto-written validation report | 1,000,000 | step 3 (Monte Carlo) |

## Source

**Traffic Volume Counts (Historical)**, NYC Department of Transportation, on NYC Open Data
(dataset id `btm5-ppia`):
https://data.cityofnewyork.us/Transportation/Traffic-Volume-Counts-Historical-/btm5-ppia/about_data

The city counts traffic with Automated Traffic Recorders at bridge crossings and
roadways. Each row is **one street segment, one direction, one day**, with 24 hourly vehicle
counts. Coverage is 2012-01-08 to 2021-05-09, 1,956 segments, and **451 million counted
vehicles**. It is a static historical dataset, made public on 5/26/2022. Downloaded on
2026-11-11.

The data counts vehicles per hour. It has no individual vehicles, so it has no IDs, speeds,
lanes or emergency flags. That gap is why the project needs the Monte Carlo step.

---

## `real/traffic_volume_counts_clean.csv`

| Column | Meaning |
|---|---|
| `count_id` | The city's count ID |
| `segment_id` | LION segment ID (the city's street-centerline map) |
| `roadway_name` | Street that was counted, with one spelling per street |
| `from_street`, `to_street` | Cross streets at each end of the segment |
| `direction` | NB / SB / EB / WB |
| `roadway_part` | `MAIN` or `SERVICE` where the city counted a road's parts separately, otherwise blank |
| `date` | YYYY-MM-DD |
| `year`, `day_of_week`, `is_weekend` | Calendar helpers |
| `hour_00` ... `hour_23` | Vehicles counted in that clock hour (`hour_00` = 12-1 AM). Blank = hour not counted |
| `hours_counted` | How many of the 24 hours have a count |
| `is_complete_day` | 1 if all 24 hours were counted |
| `daily_total` | Sum of the counted hours |
| `peak_hour`, `peak_hour_volume` | Busiest hour (0-23) and its count |
| `duplicate_key` | 1 if another row has the same segment, direction, road part and date |

**Cleaning rules.** The counts come from `real/cleaning_summary.txt`.

1. Dropped **6** exact duplicate rows (identical except for the count ID).
2. Rounded **8** fractional counts to whole vehicles.
3. Dropped **4** rows with no counts at all.
4. Gave each street one spelling, merging **1,276** raw names into **663**. For example,
   "3rd Avenue", "3 AVE" and "3RD AVENUE" all become `3 AVENUE`, and "E 57 ST" becomes
   `EAST 57 STREET`. A leading "ST" means Saint and is left alone.
5. Split direction labels such as "NB - SER" into `direction` = NB and `roadway_part` = SERVICE.
6. Converted dates to ISO format and added calendar columns.
7. Kept **255** partial-day rows but flagged them with `is_complete_day = 0`.
8. Flagged **338** rows that share a segment, direction and date (`duplicate_key = 1`). They
   could be two counters or a recount, and there's no way to tell which, so nothing was
   deleted.

## `real/corridor_calibration_profiles.csv`

These are the real counted days the generator samples from. Only complete days with no
duplicate flag from **2012-2019** are used. 2020-21 is left out because pandemic traffic
was not typical.

| role | What it is | Weekdays | Weekend days |
|---|---|---:|---:|
| `main` | Manhattan **3rd Avenue northbound** (blocks between E 1 St and E 128 St) | 106 | 76 |
| `cross` | Manhattan numbered cross streets (EAST/WEST 1-125 STREET) counted EB or WB | 214 | 152 |

Manhattan is picked out by street-name rules, because the dataset has no borough column.
The Bronx and Brooklyn also have a "3 AVENUE" and some EAST/WEST numbered streets, so the
rules use street-number ranges and directions. A few non-Manhattan segments could still
slip through.

---

## `monte_carlo/vehicles_1M.csv`

| Column | Meaning |
|---|---|
| `vehicle_id` | 1 ... 1,000,000, in arrival order |
| `arrival_time` | Simulated timestamp (milliseconds). The calendar starts on Monday 2019-10-07; **these are simulated dates, not real events** |
| `sim_time_s` | Seconds since the simulation started (what the simulator reads) |
| `intersection_id` | Where the vehicle enters the corridor (0-4) |
| `approach` | `main` = the avenue (enters at intersection 0); `cross` = a cross street |
| `direction` | NB for the avenue; cross streets alternate EB / WB |
| `lane` | 1-3 on the avenue, 1-2 on a cross street |
| `velocity_mph` | Cruising speed between lights |
| `is_emergency` | 1 = emergency vehicle |
| `regime` | `off_peak`, `am_peak`, `midday`, `pm_peak`, `evening`, `weekend` |
| `source_segment_id` | The real NYC segment whose hourly count set this vehicle's arrival rate |
| `source_date` | The date of that real count |

### How the Monte Carlo generator works (`corridor/monte_carlo.py`)

1. **Bootstrap a real day.** For each simulated day and each entry point (the avenue, plus
   5 cross streets), pick one real counted day at random from the matching pool above.
   Weekdays sample real weekdays, and weekends sample real weekends.
2. **Poisson counts.** For each hour, draw the number of arrivals from a Poisson distribution
   whose mean is that real hourly count. Real rush hours stay rush hours, but no two days
   are identical.
3. **Arrival times.** Spread those arrivals uniformly at random inside the hour. Steps 2 and
   3 together form a Poisson arrival process, the standard model for random traffic
   arrivals.
4. **Attributes.** Draw each vehicle's lane, speed and emergency flag (see the table below).

Days are generated until there are 1,000,000 vehicles. That takes **14.3 simulated days**
(about two weeks) of corridor traffic.

### What is real and what is assumed

| Field | Where it comes from |
|---|---|
| How many vehicles arrive each hour, including when rush hour happens | **Real** NYC DOT counts |
| Exact second of arrival | Monte Carlo (Poisson process) |
| `velocity_mph` | **Assumption**: normal distribution by regime, e.g. 26 mph off-peak, 21 mph PM peak (`config.SPEED_BY_REGIME`), emergency vehicles 32 mph, clipped to 8-45 mph |
| `lane` | **Assumption**: 30% / 40% / 30% across the avenue's 3 lanes, 50 / 50 on cross streets |
| `is_emergency` | **Assumption**: 0.2% of vehicles (1,951 of 1,000,000). The city doesn't publish this; the rate was chosen so preemption happens a few times an hour |

Regimes by hour: weekdays are off_peak 0-6 and 22-24, am_peak 6-10, midday 10-15,
pm_peak 15-19 and evening 19-22. Weekends are off_peak 0-8 and 22-24, weekend 8-22.

### Validation

`monte_carlo/generation_report.md` compares the generated arrivals with the real counts
hour by hour. `results/dataset/real_vs_monte_carlo_demand.png` shows the same comparison as
a chart.

- The hourly pattern correlates with the real data at **0.987** (avenue) and **0.997** (cross streets).
- Average weekday totals: avenue 26,951 simulated vs 25,425 real (+6%); one cross street
  8,892 vs 8,962. The avenue's gap is sampling noise. Each simulated day uses one random
  real day, and the 1M file holds only 10 full weekdays.

### Reproducing and file size

The generator is seeded (seed 377), so `python build_dataset.py` recreates the exact same
file. `vehicles_1M.csv` is about **88 MB**. GitHub warns about files over 50 MB and blocks
files over 100 MB. If this project goes on GitHub, add `data/monte_carlo/*.csv` to
`.gitignore` and let others rebuild the file instead of committing it.
