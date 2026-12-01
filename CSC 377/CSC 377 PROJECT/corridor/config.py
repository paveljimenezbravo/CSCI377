"""
Project-wide settings for the Adaptive Traffic Corridor (CSCI 377).

Every number that shapes the dataset, the simulation, or the benchmarks lives
here, so the team can change one value and re-run instead of hunting through
the code. Values marked ASSUMPTION are modelling choices, not facts taken from
the NYC data; README.md explains each one.
"""
from pathlib import Path

# ---------------------------------------------------------------------------
# Folders and files
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
REAL_DIR = DATA_DIR / "real"
MC_DIR = DATA_DIR / "monte_carlo"
RESULTS_DIR = PROJECT_ROOT / "results"

RAW_CSV = RAW_DIR / "Traffic_Volume_Counts_Historical.csv"
CLEAN_CSV = REAL_DIR / "traffic_volume_counts_clean.csv"
CLEANING_SUMMARY = REAL_DIR / "cleaning_summary.txt"
CALIBRATION_CSV = REAL_DIR / "corridor_calibration_profiles.csv"
VEHICLES_CSV = MC_DIR / "vehicles_1M.csv"
GENERATION_REPORT = MC_DIR / "generation_report.md"

# ---------------------------------------------------------------------------
# Source dataset: NYC DOT "Traffic Volume Counts (Historical)"
# ---------------------------------------------------------------------------
DATASET_NAME = "Traffic Volume Counts (Historical)"
DATASET_ID = "btm5-ppia"
DATASET_PAGE = ("https://data.cityofnewyork.us/Transportation/"
                "Traffic-Volume-Counts-Historical-/btm5-ppia/about_data")
DOWNLOAD_URL = "https://data.cityofnewyork.us/api/views/btm5-ppia/rows.csv?accessType=DOWNLOAD"

# ---------------------------------------------------------------------------
# Corridor geometry: a one-way northbound avenue, Manhattan style
# ---------------------------------------------------------------------------
N_INTERSECTIONS = 5
SPACING_M = (250, 250, 250, 250)    # intersection k -> k+1, metres. ASSUMPTION (~3 Manhattan blocks)
CROSS_DIRECTIONS = ("EB", "WB", "EB", "WB", "EB")   # Manhattan cross streets alternate one-way
MAIN_LANES = 3
CROSS_LANES = 2
TARGET_SPEED_MPH = 25               # NYC default speed limit = green-wave design speed
MPH_TO_MPS = 0.44704
TARGET_SPEED_MPS = TARGET_SPEED_MPH * MPH_TO_MPS

# ---------------------------------------------------------------------------
# Monte Carlo generator (corridor/monte_carlo.py)
# ---------------------------------------------------------------------------
MC_SEED = 377
MC_N_VEHICLES = 1_000_000
MC_START_DATE = "2019-10-07"   # a Monday. The calendar is simulated: these are not real events.
CALIBRATION_LAST_YEAR = 2019   # leave out 2020-21 so pandemic-era traffic doesn't skew demand
MAIN_ROAD = "3 AVENUE"         # main-street demand = real Manhattan 3rd Ave northbound counts
MAIN_ROAD_LABEL = "3rd Ave"    # visualizer label; kept separate from the calibration key
MAIN_MAX_CROSS_STREET = 128    # 3rd Ave is in Manhattan up to E 128 St (higher = the Bronx)
CROSS_MAX_STREET = 125         # E/W numbered streets up to 125 St running EB/WB = Manhattan

EMERGENCY_RATE = 0.002                  # ASSUMPTION: 2 in 1,000 vehicles are emergency vehicles
MAIN_LANE_WEIGHTS = (0.30, 0.40, 0.30)  # ASSUMPTION: share of avenue traffic in lanes 1-3
CROSS_LANE_WEIGHTS = (0.50, 0.50)

# Cruising speed between lights by traffic regime: (mean mph, std dev mph). ASSUMPTION.
SPEED_BY_REGIME = {
    "off_peak": (26.0, 4.0),
    "am_peak": (22.0, 4.0),
    "midday": (23.0, 4.0),
    "pm_peak": (21.0, 4.0),
    "evening": (24.0, 4.0),
    "weekend": (23.0, 4.0),
}
EMERGENCY_SPEED = (32.0, 5.0)
SPEED_RANGE_MPH = (8.0, 45.0)           # clip physically silly draws

# ---------------------------------------------------------------------------
# Signal timing
# ---------------------------------------------------------------------------
SAT_HEADWAY_S = 2.0       # one vehicle per lane every 2 s = 1,800 veh/h/lane (standard saturation flow)
CLEARANCE_S = 4           # yellow + all-red between phases; nobody moves
STOP_THRESHOLD_S = 2.0    # waiting longer than this at a light counts as a stop
EMERGENCY_CROSSING_S = 1.0  # other traffic holds; the signal itself keeps its normal state
LANE_CHANGE_S = 1.5         # time for traffic to clear an emergency vehicle's lane

# Fixed-timing baseline: one 90-second plan, forever
FIXED_MAIN_GREEN_S = 54
FIXED_CROSS_GREEN_S = 28
FIXED_CYCLE_S = FIXED_MAIN_GREEN_S + FIXED_CROSS_GREEN_S + 2 * CLEARANCE_S   # = 90
FIXED_OFFSETS_S = (0, 41, 17, 66, 29)   # arbitrary start times = lights not coordinated

# Adaptive controller
MIN_GREEN_S = 8
MAX_GREEN_S = 60
REST_EXTENSION_S = 2      # when nobody is waiting, re-check this often
MAX_WAIT_S = 90           # anti-starvation: anyone waiting this long is served next
EMERGENCY_WEIGHT_S = 300  # an emergency vehicle ranks as if it had already waited 5 minutes
PREEMPT_WINDOW_S = 20     # optional controller preemption threshold (disabled by default)
GREEN_WAVE_LEAD_S = 2     # open the downstream green a little before the platoon arrives
GREEN_WAVE_TAIL_S = 6     # ...and hold it a little longer for cars slower than 25 mph
VISUALIZER_SORT_DELAY_PER_OPERATION_S = 0.01  # illustrative, not measured hardware latency

# ---------------------------------------------------------------------------
# Benchmarks (run_benchmarks.py)
# ---------------------------------------------------------------------------
BENCH_SIZES = (10**3, 10**4, 10**5, 10**6)
BENCH_TRIALS = 5
BENCH_ORDERS = ("random", "sorted", "reversed")
BENCH_OPS = 1000                 # operations timed per trial for insert / delete / search
BENCH_LINEAR_SEARCH_OPS = 100    # linear scans are O(n) each, so time fewer of them
BENCH_SEED = 2026
