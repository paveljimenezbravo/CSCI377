"""
Records what the corridor simulation does, for the animated visualizer.

simulation.run_corridor(..., recorder=TraceRecorder()) calls the recorder at four moments:

    queued(vehicle, light, time)              a vehicle reaches a stop line and joins its queue
    lane_changed(vehicle, light, from, to, time) an emergency routes or queued traffic yields
    released(vehicle, light, tick)            a vehicle crosses the stop line on a green
    signal(light, tick, state, preempting)    after the light's controller has updated

The recorder only writes things down; it never changes what the simulation does.
So the visualizer (visualizer/index.html) replays exactly the run that produced
the numbers, and adds no traffic logic of its own.

run_scenario() runs the fixed-timing baseline ("normal" lights) once, then the adaptive
(greedy) controller once per sorting algorithm, all on the same vehicles; pack() cuts one
time window out of a run as compact JSON. run_visualizer.py writes the result
to visualizer/trace.js.
"""
import numpy as np

from . import config as cfg
from .controllers import CROSS, MAIN
from .simulation import run_corridor
from .sorting import SORTING_ALGORITHMS

SIGNAL_CODES = {MAIN: 0, CROSS: 1, None: 2}     # avenue green / cross-street green / yellow + all-red
APPROACH_CODES = {MAIN: 0, CROSS: 1}


def _ds(seconds, origin):
    """Seconds -> whole tenths of a second after `origin` (keeps trace.js small)."""
    return int(round((seconds - origin) * 10))


class TraceRecorder:
    """Everything the visualizer needs from one run of the corridor."""

    def __init__(self, n_lights=cfg.N_INTERSECTIONS):
        self.vehicles = {}      # vid -> the simulation's Vehicle object (approach, lane, speed, ...)
        self.hops = {}          # vid -> [[light, joined, released, lane], ...] in the order visited
        self.lane_changes = {}  # vid -> [[hop, from_lane, to_lane, time], ...]
        self.signals = [[] for _ in range(n_lights)]    # per light: (tick, state) at every change
        self.preempt = [[] for _ in range(n_lights)]    # per light: (tick, on/off) at every change
        self._signal_now = [object()] * n_lights        # sentinel: the first update always records
        self._preempt_now = [False] * n_lights

    # ------------------------------------------------------------------ hooks
    def queued(self, v, light, at_time, lane=None):
        hops = self.hops.get(v.vid)
        if hops is None:
            hops = self.hops[v.vid] = []
            self.vehicles[v.vid] = v
        hops.append([light, at_time, None, v.lane if lane is None else lane])

    def released(self, v, light, tick):
        self.hops[v.vid][-1][2] = tick

    def lane_changed(self, v, light, from_lane, to_lane, at_time, update_hop_lane=True):
        hops = self.hops[v.vid]
        hop = len(hops) - 1
        if hops[hop][0] != light:
            raise ValueError(f"Vehicle {v.vid} changed lanes at a light where it is not queued")
        if update_hop_lane:
            hops[hop][3] = to_lane
        self.lane_changes.setdefault(v.vid, []).append(
            [hop, from_lane, to_lane, at_time])

    def signal(self, light, tick, state, preempting):
        if state != self._signal_now[light]:
            self.signals[light].append((tick, state))
            self._signal_now[light] = state
        if preempting != self._preempt_now[light]:
            self.preempt[light].append((tick, preempting))
            self._preempt_now[light] = preempting

    # ------------------------------------------------------------------ packing
    def waiting_series(self, start_s, end_s):
        """Vehicles queued at red lights at the end of each second in [start_s, end_s)."""
        joins = np.sort([h[1] for hops in self.hops.values() for h in hops])
        releases = np.sort([h[2] if h[2] is not None else np.inf
                            for hops in self.hops.values() for h in hops])
        ticks = np.arange(int(start_s), int(end_s))
        joined = np.searchsorted(joins, ticks, side="right")
        left = np.searchsorted(releases, ticks, side="right")
        return (joined - left).tolist()

    def pack(self, start_s, end_s, history_s=300, margin_s=30):
        """This run cut to the window [start_s, end_s), ready for json.dumps.

        Times are tenths of a second after start_s (negative = before the window).
        Vehicles seen within history_s before the window are kept too, so the
        time-space view has a past when playback starts.
        """
        lo, hi = start_s - history_s - margin_s, end_s + margin_s
        vehicles, summary_rows = [], []
        yielding_lane_changes = sum(
            start_s <= tick < end_s
            for vid, changes in self.lane_changes.items()
            if not self.vehicles[vid].emergency
            for _, _, _, tick in changes
        )
        for vid, hops in self.hops.items():
            if hops[-1][2] is None:                      # never released: run stopped early
                continue
            first, last = hops[0][1], hops[-1][2]
            v = self.vehicles[vid]
            wait = sum(released - joined for _, joined, released, _ in hops)
            if start_s <= first < end_s:
                summary_rows.append((v.approach, v.emergency, wait, last))
            if first >= hi or last < lo:
                continue
            times = []
            for _, joined, released, _ in hops:
                times += [_ds(joined, start_s), _ds(released, start_s)]
            vehicles.append([vid, APPROACH_CODES[v.approach], v.lane, int(v.emergency),
                             int(round(v.speed_mps * 10)), hops[0][0], int(round(wait * 10)), times,
                             [hop[3] for hop in hops],
                             [[hop, old, new, _ds(tick, start_s)]
                              for hop, old, new, tick in self.lane_changes.get(vid, [])]])
        vehicles.sort(key=lambda row: row[7][0])

        signals = []
        for changes in self.signals:
            before = [c for c in changes if c[0] <= lo]
            kept = ([(lo, before[-1][1])] if before else []) + [c for c in changes if lo < c[0] < hi]
            signals.append([[_ds(tick, start_s), SIGNAL_CODES[state]] for tick, state in kept])

        preempt = []
        for changes in self.preempt:
            spans, opened = [], None
            for tick, on in changes:
                if on:
                    opened = tick
                elif opened is not None:
                    spans.append((opened, tick))
                    opened = None
            if opened is not None:
                spans.append((opened, hi))
            preempt.append([[_ds(a, start_s), _ds(b, start_s)] for a, b in spans if b > lo and a < hi])

        waiting = self.waiting_series(start_s, end_s)
        return {"summary": _summary(summary_rows, start_s, end_s, waiting, yielding_lane_changes),
                "signals": signals, "preempt": preempt, "waiting": waiting, "vehicles": vehicles}


def _summary(rows, start_s, end_s, waiting, yielding_lane_changes):
    """Window results for vehicles that ARRIVED in [start_s, end_s) (whole trips, so a car
    still queued when the window closes counts with its full wait)."""
    def mean(values):
        values = list(values)
        return round(float(np.mean(values)), 1) if values else None

    waits = [w for _, _, w, _ in rows]
    return {
        "arrivals": len(rows),
        "avg_wait_s": mean(waits),
        "avg_wait_avenue_s": mean(w for a, _, w, _ in rows if a == MAIN),
        "avg_wait_cross_s": mean(w for a, _, w, _ in rows if a == CROSS),
        "p95_wait_s": round(float(np.percentile(waits, 95)), 1) if waits else None,
        "emergency_vehicles": sum(1 for _, e, _, _ in rows if e),
        "emergency_avg_wait_s": mean(w for _, e, w, _ in rows if e),
        "finished_in_window": sum(1 for *_, last in rows if last < end_s),
        "max_waiting": max(waiting) if waiting else 0,
        "yielding_lane_changes": yielding_lane_changes,
    }


BASELINE_RUN = "Fixed timing"                  # the visualizer's top corridor: normal lights
BASELINE_CONTROLLER = "Fixed (baseline)"
ADAPTIVE_CONTROLLER = "Adaptive (greedy only)"
VISUALIZER_SORTS = ("HeapSort", "QuickSort")  # Timsort stays in the benchmarks only


def run_scenario(vehicles, start_s, end_s, sim_start_s, history_s=300, log=None):
    """Pack one recorded window for the baseline and for each sorting algorithm.

    BASELINE_RUN is the fixed 90-second plan with first-come-first-served lanes (no sorting).
    Every other run is the adaptive greedy controller using that sorting algorithm.
    """
    jobs = [(BASELINE_RUN, BASELINE_CONTROLLER, "HeapSort")]   # FIFO lanes never call the sorter
    jobs += [(name, ADAPTIVE_CONTROLLER, name) for name in VISUALIZER_SORTS]
    runs = {}
    for name, controller, sorter in jobs:
        recorder = TraceRecorder()
        result = run_corridor(vehicles, controller, start_s=sim_start_s, end_s=end_s,
                              recorder=recorder, sorting_algorithm=sorter)
        runs[name] = recorder.pack(start_s, end_s, history_s)
        runs[name]["summary"]["sorting_time_ms"] = result.metrics["sorting_time_s"] * 1000
        if log:
            log(f"      {name:<10} sorting {runs[name]['summary']['sorting_time_ms']:6.1f} ms, "
                f"{len(runs[name]['vehicles']):,} vehicles in the window")
    return runs


def geometry():
    """The corridor layout the page draws, straight from config.py."""
    return {
        "lights": cfg.N_INTERSECTIONS,
        "spacing_m": list(cfg.SPACING_M),
        "main_lanes": cfg.MAIN_LANES,
        "cross_lanes": cfg.CROSS_LANES,
        "cross_directions": list(cfg.CROSS_DIRECTIONS),
        "clearance_s": cfg.CLEARANCE_S,
        "sat_headway_s": cfg.SAT_HEADWAY_S,
        "target_speed_mph": cfg.TARGET_SPEED_MPH,
        "lane_change_s": cfg.LANE_CHANGE_S,
        "preempt_window_s": cfg.PREEMPT_WINDOW_S,
        "min_green_s": cfg.MIN_GREEN_S,
        "max_green_s": cfg.MAX_GREEN_S,
        "fixed_cycle_s": cfg.FIXED_CYCLE_S,
    }
