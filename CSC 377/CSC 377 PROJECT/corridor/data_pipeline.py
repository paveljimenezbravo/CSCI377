"""
Dataset steps 1 and 2: download the NYC DOT counts, then clean them.

    raw file   -> data/raw/Traffic_Volume_Counts_Historical.csv   (never edited)
    clean file -> data/real/traffic_volume_counts_clean.csv

Each row of the source is one street segment, one direction, one day, with
24 hourly vehicle counts. data/README.md lists every cleaning rule below.
"""
import re
import shutil
import time
import urllib.request

import pandas as pd

from . import config

# hour_00 = 12:00-1:00 AM ... hour_23 = 11:00 PM-12:00 AM
HOUR_COLS = [f"hour_{h:02d}" for h in range(24)]

_SUFFIXES = {"AVE": "AVENUE", "AV": "AVENUE", "ST": "STREET", "STR": "STREET",
             "BLVD": "BOULEVARD", "PKWY": "PARKWAY", "RD": "ROAD", "PL": "PLACE",
             "DR": "DRIVE", "EXPY": "EXPRESSWAY", "EXPWY": "EXPRESSWAY", "HWY": "HIGHWAY",
             "LN": "LANE", "CT": "COURT", "TER": "TERRACE", "TPKE": "TURNPIKE"}
_PREFIXES = {"E": "EAST", "W": "WEST", "N": "NORTH", "S": "SOUTH"}
_ROAD_PARTS = {"": "", "MAIN": "MAIN", "MR": "MAIN", "SER": "SERVICE", "SR": "SERVICE"}


def download_raw(force=False, attempts=3):
    """Download the raw CSV from NYC Open Data. Skipped if the file already exists."""
    target = config.RAW_CSV
    if target.exists() and not force:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part")
    request = urllib.request.Request(config.DOWNLOAD_URL,
                                     headers={"User-Agent": "csci377-traffic-project"})
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(request, timeout=300) as response, open(partial, "wb") as out:
                shutil.copyfileobj(response, out)
            partial.replace(target)
            return target
        except OSError as error:            # urllib's errors are all OSError subclasses
            if attempt == attempts:
                raise RuntimeError(f"Download failed after {attempts} tries: {error}") from error
            time.sleep(5 * attempt)         # the city API sometimes answers "service unavailable"


def normalize_street(name):
    """One spelling per street: '3rd Avenue', '3 AVE' and '3RD AVENUE' all become '3 AVENUE'."""
    if not isinstance(name, str):
        return ""
    text = re.sub(r"\s+", " ", name.upper().replace(".", " ")).strip()
    text = re.sub(r"\b(\d+)(ST|ND|RD|TH)\b", r"\1", text)      # 3RD -> 3
    words = text.split(" ")
    if len(words) > 1 and words[0] in _PREFIXES:                # E 57 ST -> EAST 57 ST
        words[0] = _PREFIXES[words[0]]
    if len(words) > 1 and words[-1] in _SUFFIXES:               # ... 57 ST -> ... 57 STREET
        words[-1] = _SUFFIXES[words[-1]]                        # (a leading ST = Saint, untouched)
    return " ".join(words)


def split_direction(raw):
    """'NB - SER' -> ('NB', 'SERVICE'); 'WB-MR' -> ('WB', 'MAIN'); 'EB' -> ('EB', '')."""
    text = str(raw).upper().replace(" ", "")
    base, _, part = text.partition("-")
    return base, _ROAD_PARTS.get(part, part)


def clean_counts(raw_path=None):
    """Clean the raw counts. Returns (clean DataFrame, summary dict of what changed)."""
    raw = pd.read_csv(raw_path or config.RAW_CSV)
    source_hours = list(raw.columns[7:31])
    if len(source_hours) != 24:
        raise ValueError(f"Expected 24 hourly columns, found {len(source_hours)}")
    summary = {"raw_rows": len(raw), "raw_roadway_names": int(raw["Roadway Name"].nunique())}

    df = raw.rename(columns={"ID": "count_id", "SegmentID": "segment_id",
                             "Roadway Name": "roadway_name", "From": "from_street",
                             "To": "to_street", "Direction": "direction", "Date": "date",
                             **dict(zip(source_hours, HOUR_COLS))})

    # 1. Exact duplicates: identical in every column except the count ID.
    exact = df.drop(columns="count_id").duplicated()
    summary["exact_duplicates_dropped"] = int(exact.sum())
    df = df[~exact].copy()

    # 2. Counts are whole vehicles: round the handful of fractional cells.
    hours = df[HOUR_COLS].apply(pd.to_numeric, errors="coerce")
    summary["fractional_cells_rounded"] = int((hours.notna() & (hours % 1 != 0)).sum().sum())
    df[HOUR_COLS] = hours.round().astype("Int64")

    # 3. Drop rows with no usable counts (every hour blank, or every hour zero).
    hours_counted = df[HOUR_COLS].notna().sum(axis=1)
    no_data = (hours_counted == 0) | (df[HOUR_COLS].sum(axis=1) == 0)
    summary["empty_rows_dropped"] = int(no_data.sum())
    df = df[~no_data].copy()

    # 4. One spelling per street.
    for col in ("roadway_name", "from_street", "to_street"):
        df[col] = df[col].map(normalize_street)
    summary["clean_roadway_names"] = int(df["roadway_name"].nunique())

    # 5. Direction -> compass direction + which part of the road (main road / service road).
    pairs = [split_direction(d) for d in df["direction"]]
    df["direction"] = [base for base, _ in pairs]
    df["roadway_part"] = [part for _, part in pairs]

    # 6. Dates: ISO format plus calendar helpers.
    dates = pd.to_datetime(df["date"], format="%m/%d/%Y")
    df["date"] = dates.dt.strftime("%Y-%m-%d")
    df["year"] = dates.dt.year
    df["day_of_week"] = dates.dt.day_name().str[:3]
    df["is_weekend"] = (dates.dt.dayofweek >= 5).astype(int)

    # 7. Derived totals. Partial days are kept but flagged; their total covers counted hours only.
    counted = df[HOUR_COLS]
    df["hours_counted"] = counted.notna().sum(axis=1)
    df["is_complete_day"] = (df["hours_counted"] == 24).astype(int)
    df["daily_total"] = counted.sum(axis=1).astype(int)
    df["peak_hour"] = counted.astype("float64").fillna(-1).to_numpy().argmax(axis=1)  # column i = hour i
    df["peak_hour_volume"] = counted.max(axis=1).astype(int)

    # 8. Flag (rather than guess about) rows that share segment + direction + date.
    key = ["segment_id", "direction", "roadway_part", "date"]
    df["duplicate_key"] = df.duplicated(key, keep=False).astype(int)

    columns = ["count_id", "segment_id", "roadway_name", "from_street", "to_street",
               "direction", "roadway_part", "date", "year", "day_of_week", "is_weekend",
               *HOUR_COLS, "hours_counted", "is_complete_day", "daily_total",
               "peak_hour", "peak_hour_volume", "duplicate_key"]
    df = df[columns].sort_values(["date", "segment_id", "direction", "count_id"])
    df = df.reset_index(drop=True)

    summary.update({
        "clean_rows": len(df),
        "partial_day_rows_kept_and_flagged": int((df["is_complete_day"] == 0).sum()),
        "duplicate_key_rows_flagged": int(df["duplicate_key"].sum()),
        "segments": int(df["segment_id"].nunique()),
        "first_date": df["date"].min(),
        "last_date": df["date"].max(),
        "vehicles_counted": int(df["daily_total"].sum()),
    })
    return df, summary
