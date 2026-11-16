"""
Records what the corridor simulation does, for the animated visualizer.

simulation.run_corridor(..., recorder=TraceRecorder()) calls the recorder at three moments:

    queued(vehicle, light, time)              a vehicle reaches a stop line and joins its queue
    released(vehicle, light, tick)            a vehicle crosses the stop line on a green
    signal(light, tick, state, preempting)    after the light's controller has updated

The recorder only writes things down; it never changes what the simulation does.
So the visualizer (visualizer/index.html) replays exactly the run that produced
the numbers, and adds no traffic logic of its own.

run_scenario() runs every controller on the same vehicles, and pack() cuts one
time window out of a run as compact JSON. run_visualizer.py writes the result
to visualizer/trace.js.
"""
import numpy as np

from . import config as cfg
from .controllers import CROSS, MAIN
from .simulation import CONTROLLERS, run_corridor

SIGNAL_CODES = {MAIN: 0, CROSS: 1, None: 2}     # avenue green / cross-street green / yellow + all-red
APPROACH_CODES = {MAIN: 0, CROSS: 1}


def _ds(seconds, origin):
    """Seconds -> whole tenths of a second after `origin` (keeps trace.js small)."""
    return int(round((seconds - origin) * 10))


class TraceRecorder:
    """Everything the visualizer needs from one run of the corridor."""

    def __init__(self, n_lights=cfg.N_INTERSECTIONS):
        self.vehicles = {}      # vid -> the simulation's Vehicle object (approach, lane, speed, ...)
        self.hops = {}          # vid -> [[light, joined, released], ...] in the order visited
        self.signals = [[] for _ in range(n_lights)]    # per light: (tick, state) at every change
        self.preempt = [[] for _ in range(n_lights)]    # per light: (tick, on/off) at every change
        self._signal_now = [object()] * n_lights        # sentinel: the first update always records
        self._preempt_now = [False] * n_lights

    # ------------------------------------------------------------------ hooks
    def queued(self, v, light, at_time):
        hops = self.hops.get(v.vid)
        if hops is None:
            hops = self.hops[v.vid] = []
            self.vehicles[v.vid] = v
        hops.append([light, at_time, None])

    def released(self, v, light, tick):
        self.hops[v.vid][-1][2] = tick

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
        for vid, hops in self.hops.items():
            if hops[-1][2] is None:                      # never released: run stopped early
                continue
            first, last = hops[0][1], hops[-1][2]
            v = self.vehicles[vid]
            wait = sum(released - joined for _, joined, released in hops)
            if start_s <= first < end_s:
                summary_rows.append((v.approach, v.emergency, wait, last))
            if first >= hi or last < lo:
                continue
            times = []
            for _, joined, released in hops:
                times += [_ds(joined, start_s), _ds(released, start_s)]
            vehicles.append([vid, APPROACH_CODES[v.approach], v.lane, int(v.emergency),
                             int(round(v.speed_mps * 10)), hops[0][0], int(round(wait * 10)), times])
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
        return {"summary": _summary(summary_rows, start_s, end_s, waiting),
                "signals": signals, "preempt": preempt, "waiting": waiting, "vehicles": vehicles}


def _summary(rows, start_s, end_s, waiting):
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
    }


def run_scenario(vehicles, start_s, end_s, sim_start_s, history_s=300, log=None):
    """Run every controller on the same vehicles and pack the window of each run."""
    runs = {}
    for name in CONTROLLERS:
        recorder = TraceRecorder()
        result = run_corridor(vehicles, name, start_s=sim_start_s, end_s=end_s, recorder=recorder)
        runs[name] = recorder.pack(start_s, end_s, history_s)
        if log:
            log(f"      {name:<24} {result.metrics['runtime_s']:.1f} s, "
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
        "preempt_window_s": cfg.PREEMPT_WINDOW_S,
        "min_green_s": cfg.MIN_GREEN_S,
        "max_green_s": cfg.MAX_GREEN_S,
        "fixed_cycle_s": cfg.FIXED_CYCLE_S,
    }
