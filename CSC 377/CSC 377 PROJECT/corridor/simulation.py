"""
The multi-intersection corridor simulation.

Vehicles drive north along an avenue through N_INTERSECTIONS traffic lights,
and a cross street feeds each intersection from the side. Time moves in
1-second ticks. Every tick:

  1. vehicles reaching a stop line join their lane's queue (new arrivals from
     the Monte Carlo data, or avenue vehicles arriving from the previous light);
  2. each intersection's controller decides who has the green;
  3. every lane with a green light releases at most one vehicle per
     SAT_HEADWAY_S seconds (= 1,800 vehicles per hour per lane).

An avenue vehicle released at light k drives to light k+1 at its own cruising
speed (travel time = distance / speed); cross-street vehicles leave the corridor
once they cross. A vehicle's wait = total time spent queued at red lights.

Simplifications (also listed in README.md): no turning traffic, no acceleration
or deceleration, and queues have unlimited room (no spill-back into the
previous intersection).
"""
import heapq
import math
import time
from collections import deque
from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import config as cfg
from .controllers import CROSS, MAIN, AdaptiveController, FixedTimeController, green_wave_offsets
from .queues import EmergencyHeap, FifoLane, PriorityLane

# Name -> function that builds the controller for intersection k.
CONTROLLERS = {
    "Fixed (baseline)": lambda k: FixedTimeController(cfg.FIXED_OFFSETS_S[k]),
    "Fixed + green wave": lambda k: FixedTimeController(green_wave_offsets()[k]),
    "Adaptive (greedy only)": lambda k: AdaptiveController(green_wave=False),
    "Adaptive + green wave": lambda k: AdaptiveController(green_wave=True),
}

SIM_COLUMNS = ["vehicle_id", "sim_time_s", "intersection_id", "approach", "lane",
               "velocity_mph", "is_emergency", "regime"]


class Vehicle:
    """One vehicle moving through the corridor (built from a Monte Carlo row)."""

    __slots__ = ("vid", "arrival", "entry", "approach", "lane", "speed_mps", "emergency",
                 "regime", "queued_at", "wait", "stops", "finished")

    def __init__(self, vid, arrival, entry, approach, lane, speed_mph, emergency, regime):
        self.vid = vid
        self.arrival = arrival          # seconds since the start of the simulated calendar
        self.entry = entry              # intersection where it enters the corridor
        self.approach = approach        # MAIN (avenue) or CROSS
        self.lane = lane                # 0-based lane index on its approach
        self.speed_mps = speed_mph * cfg.MPH_TO_MPS
        self.emergency = emergency
        self.regime = regime
        self.queued_at = arrival        # when it joined its current queue
        self.wait = 0.0                 # total seconds queued so far
        self.stops = 0                  # lights where it waited longer than STOP_THRESHOLD_S
        self.finished = None            # time it left the corridor


class Intersection:
    """One signalized intersection: avenue lanes (MAIN) and cross-street lanes (CROSS)."""

    def __init__(self, index, priority_lanes):
        lane_type = PriorityLane if priority_lanes else FifoLane
        self.index = index
        self.lanes = {MAIN: [lane_type() for _ in range(cfg.MAIN_LANES)],
                      CROSS: [lane_type() for _ in range(cfg.CROSS_LANES)]}
        self.emergency = EmergencyHeap()
        self.signal = MAIN              # approach with green right now; None during clearance
        self.max_queue = 0

    def enqueue(self, vehicle, at_time, now):
        vehicle.queued_at = at_time
        lane = self.lanes[vehicle.approach][vehicle.lane]
        lane.push(vehicle, now)
        if len(lane.queue) > self.max_queue:
            self.max_queue = len(lane.queue)

    def reorder(self, approach, now):
        for lane in self.lanes[approach]:
            lane.reorder(now)

    def total_wait(self, approach, now):
        return sum(lane.total_wait(now) for lane in self.lanes[approach])

    def oldest_wait(self, approach, now):
        return max(lane.oldest_wait(now) for lane in self.lanes[approach])

    def longest_queue(self, approach):
        return max(len(lane.queue) for lane in self.lanes[approach])


@dataclass
class SimResult:
    controller: str
    metrics: dict
    vehicles: pd.DataFrame          # one row per vehicle: wait, stops, finish time, ...


def load_vehicles(path=None, start_s=0.0, end_s=86400.0):
    """Vehicles from the Monte Carlo CSV whose arrival falls in [start_s, end_s)."""
    frame = pd.read_csv(path or cfg.VEHICLES_CSV, usecols=SIM_COLUMNS)
    in_window = (frame["sim_time_s"] >= start_s) & (frame["sim_time_s"] < end_s)
    return frame[in_window].reset_index(drop=True)


def run_corridor(vehicles, controller="Adaptive + green wave", start_s=None, end_s=None,
                 drain_s=7200, recorder=None):
    """Simulate the corridor with one controller.

    vehicles  DataFrame of Monte Carlo rows (columns in SIM_COLUMNS)
    start_s / end_s  the measured window (default: the whole hours the arrivals cover)
    drain_s   extra time after end_s to let queued vehicles finish
    recorder  optional trace.TraceRecorder: writes down every queue join, release and
              signal change for the visualizer. It never changes the result.
    """
    controllers = [CONTROLLERS[controller](k) for k in range(cfg.N_INTERSECTIONS)]
    corridor = [Intersection(k, controllers[0].uses_priority_lanes)
                for k in range(cfg.N_INTERSECTIONS)]
    for k, ctrl in enumerate(controllers):
        ctrl.attach(corridor[k])
    for k in range(cfg.N_INTERSECTIONS - 1):
        if hasattr(controllers[k], "link_downstream"):
            controllers[k].link_downstream(controllers[k + 1], cfg.SPACING_M[k])

    fleet = [Vehicle(int(r.vehicle_id), float(r.sim_time_s), int(r.intersection_id), r.approach,
                     int(r.lane) - 1, float(r.velocity_mph), bool(r.is_emergency), r.regime)
             for r in vehicles.itertuples(index=False)]
    fleet.sort(key=lambda v: v.arrival)
    if start_s is None:
        start_s = math.floor(fleet[0].arrival / 3600) * 3600
    if end_s is None:
        end_s = math.floor(fleet[-1].arrival / 3600 + 1) * 3600
    # Telemetry: emergency vehicles announce their ETA to the first light ahead of them.
    for v in fleet:
        if v.emergency:
            corridor[v.entry].emergency.push(v.arrival, v.vid, v.approach)

    started = time.perf_counter()
    pending = deque(fleet)
    transit = []                    # min-heap: (arrival time at next light, seq, vehicle, light)
    seq = 0
    in_system = 0
    last = cfg.N_INTERSECTIONS - 1
    spacing = cfg.SPACING_M
    headway = cfg.SAT_HEADWAY_S
    stop_threshold = cfg.STOP_THRESHOLD_S
    pairs = list(zip(corridor, controllers))
    t = int(start_s)
    t_stop = int(end_s) + drain_s
    while t < t_stop:
        while pending and pending[0].arrival <= t:                  # 1a. new arrivals
            v = pending.popleft()
            corridor[v.entry].enqueue(v, v.arrival, t)
            in_system += 1
            if recorder is not None:
                recorder.queued(v, v.entry, v.arrival)
        while transit and transit[0][0] <= t:                       # 1b. arrivals from upstream
            eta, _, v, k = heapq.heappop(transit)
            corridor[k].enqueue(v, eta, t)
            if recorder is not None:
                recorder.queued(v, k, eta)
        for x, ctrl in pairs:
            ctrl.update(t)                                          # 2. signals
            signal = x.signal
            if recorder is not None:
                recorder.signal(x.index, t, signal, ctrl.preempting)
            if signal is None:
                continue
            for lane in x.lanes[signal]:                            # 3. discharge
                if lane.queue and lane.next_release <= t:
                    v = lane.pop()
                    lane.next_release = t + headway
                    waited = t - v.queued_at
                    v.wait += waited
                    if waited > stop_threshold:
                        v.stops += 1
                    if v.emergency:
                        x.emergency.clear(v.vid)
                    if recorder is not None:
                        recorder.released(v, x.index, t)
                    if v.approach == MAIN and x.index < last:
                        eta = t + spacing[x.index] / v.speed_mps
                        heapq.heappush(transit, (eta, seq, v, x.index + 1))
                        seq += 1
                        if v.emergency:
                            corridor[x.index + 1].emergency.push(eta, v.vid, MAIN)
                    else:
                        v.finished = t
                        in_system -= 1
        t += 1
        if t >= end_s and in_system == 0 and not pending:
            break

    metrics = _metrics(fleet, corridor, controllers, start_s, end_s)
    metrics["runtime_s"] = time.perf_counter() - started
    per_vehicle = pd.DataFrame({
        "vehicle_id": [v.vid for v in fleet],
        "approach": [v.approach for v in fleet],
        "regime": [v.regime for v in fleet],
        "is_emergency": [int(v.emergency) for v in fleet],
        "arrival_s": [v.arrival for v in fleet],
        "wait_s": [v.wait for v in fleet],
        "stops": [v.stops for v in fleet],
        "finished_s": [v.finished for v in fleet],
    })
    return SimResult(controller, metrics, per_vehicle)


def _mean(values):
    values = list(values)
    return float(np.mean(values)) if values else float("nan")


def _metrics(fleet, corridor, controllers, start_s, end_s):
    done = [v for v in fleet if v.finished is not None]
    waits = np.array([v.wait for v in done]) if done else np.zeros(1)
    avenue = [v for v in done if v.approach == MAIN]
    cross = [v for v in done if v.approach == CROSS]
    emergency = [v for v in done if v.emergency]
    return {
        "vehicles": len(fleet),
        "completed": len(done),
        "throughput_vph": sum(1 for v in done if v.finished <= end_s) / ((end_s - start_s) / 3600),
        "in_corridor_at_end": sum(1 for v in fleet if v.finished is None or v.finished > end_s),
        "avg_wait_s": float(waits.mean()),
        "p95_wait_s": float(np.percentile(waits, 95)),
        "avg_wait_avenue_s": _mean(v.wait for v in avenue),
        "avg_wait_cross_s": _mean(v.wait for v in cross),
        "avg_stops_avenue": _mean(v.stops for v in avenue),
        "emergency_vehicles": len(emergency),
        "emergency_avg_wait_s": _mean(v.wait for v in emergency),
        "max_queue": max(x.max_queue for x in corridor),
        "phase_switches": sum(c.switches for c in controllers),
        "preemptions": sum(c.preemptions for c in controllers),
    }


def wait_by_hour(result):
    """Average wait per vehicle by hour of arrival (finished vehicles only)."""
    done = result.vehicles[result.vehicles["finished_s"].notna()]
    hour = (done["arrival_s"] // 3600 % 24).astype(int)
    table = done.groupby(hour)["wait_s"].mean().rename("avg_wait_s").reset_index()
    table = table.rename(columns={"arrival_s": "hour"})
    table.insert(0, "controller", result.controller)
    return table
