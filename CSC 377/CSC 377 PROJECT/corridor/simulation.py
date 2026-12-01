"""
The multi-intersection corridor simulation.

Vehicles drive north along an avenue through N_INTERSECTIONS traffic lights,
and a cross street feeds each intersection from the side. Time moves in
1-second ticks. Every tick:

  1. vehicles reaching a stop line join their lane's queue (new arrivals from
     the Monte Carlo data, or avenue vehicles arriving from the previous light);
  2. avenue emergency vehicles use the center lane; ordinary vehicles move aside
     from that lane before the emergency crosses;
  3. each intersection's controller decides who has the green;
  4. every lane with a green light releases at most one vehicle per
     SAT_HEADWAY_S seconds (= 1,800 vehicles per hour per lane).

An avenue vehicle released at light k drives to light k+1 at its own cruising
speed (travel time = distance / speed); cross-street vehicles leave the corridor
once they cross. Emergency vehicles may cross red after the lane-change clearance.
A vehicle's wait is its total time queued, including time yielding to an emergency.

Simplifications (also listed in README.md): no turning traffic, no acceleration
or deceleration, lane changes only model queued cars yielding at an intersection,
and queues have unlimited room (no spill-back into the previous intersection).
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
from .sorting import SORTING_ALGORITHMS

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
                 "regime", "queued_at", "wait", "stops", "finished", "emergency_ready_at")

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
        self.emergency_ready_at = arrival


class Intersection:
    """One signalized intersection: avenue lanes (MAIN) and cross-street lanes (CROSS)."""

    def __init__(self, index, priority_lanes, sorter, sort_delay_per_operation_s=0.0,
                 sort_sample_callback=None):
        self.index = index
        if priority_lanes:
            self.lanes = {
                MAIN: [PriorityLane(sorter, sort_delay_per_operation_s, sort_sample_callback,
                                    index * 100 + lane)
                       for lane in range(cfg.MAIN_LANES)],
                CROSS: [PriorityLane(sorter, sort_delay_per_operation_s, sort_sample_callback,
                                     index * 100 + cfg.MAIN_LANES + lane)
                        for lane in range(cfg.CROSS_LANES)],
            }
        else:
            self.lanes = {MAIN: [FifoLane() for _ in range(cfg.MAIN_LANES)],
                          CROSS: [FifoLane() for _ in range(cfg.CROSS_LANES)]}
        self.emergency = EmergencyHeap()
        self.signal = MAIN              # approach with green right now; None during clearance
        self.max_queue = 0
        self.yielding_lane_changes = 0
        self.emergency_clear_until = 0
        self.clearing_approach = None
        self.clearing_lane = None

    def enqueue(self, vehicle, at_time, now, recorder=None, target_lane=None):
        route_from = None
        if vehicle.emergency:
            lanes = self.lanes[vehicle.approach]
            target_index = vehicle.lane if target_lane is None else target_lane
            if target_index != vehicle.lane:
                route_from = vehicle.lane
            lane = lanes[target_index]
            has_ordinary_queue = any(not queued.emergency for queued in lane.queue)
            clearance_at = at_time
            if route_from is not None or has_ordinary_queue:
                clearance_at += cfg.LANE_CHANGE_S
            vehicle.emergency_ready_at = max(clearance_at, lane.next_release)
            if route_from is not None:
                vehicle.lane = target_index
                self._yield_lane(vehicle, at_time, now, recorder, avoid_lane=route_from)
            else:
                self._yield_lane(vehicle, at_time, now, recorder)
        else:
            lane = self.lanes[vehicle.approach][vehicle.lane]
            emergency_waiting = any(queued.emergency for queued in lane.queue)
            emergency_crossing = (
                self.emergency_clear_until > at_time
                and vehicle.approach == self.clearing_approach
                and vehicle.lane == self.clearing_lane
            )
            if emergency_waiting or emergency_crossing:
                target_index = self._neighbor_lane(vehicle.approach, vehicle.lane)
                if target_index is not None:
                    route_from = vehicle.lane
                    vehicle.lane = target_index
                    for queued in lane.queue:
                        if queued.emergency:
                            queued.emergency_ready_at = max(
                                queued.emergency_ready_at, at_time + cfg.LANE_CHANGE_S)
                    self.yielding_lane_changes += 1
        vehicle.queued_at = at_time
        lane = self.lanes[vehicle.approach][vehicle.lane]
        if vehicle.emergency:
            lane.push_emergency(vehicle, now)
        else:
            lane.push(vehicle, now)
        if len(lane.queue) > self.max_queue:
            self.max_queue = len(lane.queue)
        return route_from

    def _yield_lane(self, emergency, at_time, now, recorder, avoid_lane=None):
        approach_lanes = self.lanes[emergency.approach]
        source_index = emergency.lane
        target_index = self._neighbor_lane(emergency.approach, source_index, avoid_lane)
        if target_index is None:
            return
        source, target = approach_lanes[source_index], approach_lanes[target_index]
        waiting = list(source.queue)
        source.queue.clear()
        for vehicle in waiting:
            if vehicle.emergency:
                source.push(vehicle, now)
                continue
            from_lane = vehicle.lane
            vehicle.lane = target_index
            target.push(vehicle, now)
            self.yielding_lane_changes += 1
            if recorder is not None:
                recorder.lane_changed(vehicle, self.index, from_lane, target_index, at_time)
        self.max_queue = max(self.max_queue, len(source.queue), len(target.queue))

    def _neighbor_lane(self, approach, source_index, avoid_lane=None):
        lanes = self.lanes[approach]
        neighbors = [i for i in (source_index - 1, source_index + 1)
                     if 0 <= i < len(lanes)]
        if avoid_lane is not None and any(i != avoid_lane for i in neighbors):
            neighbors = [i for i in neighbors if i != avoid_lane]
        if not neighbors:
            return None
        return min(neighbors, key=lambda i: (len(lanes[i].queue), i))

    def ready_emergency(self):
        ready = [
            (vehicle.queued_at, approach, lane, vehicle)
            for approach, lanes in self.lanes.items()
            for lane in lanes
            for vehicle in lane.queue
            if vehicle.emergency
        ]
        if not ready:
            return None
        _, approach, lane, vehicle = min(ready, key=lambda item: item[0])
        return approach, lane, vehicle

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
                 drain_s=7200, recorder=None, sorting_algorithm="HeapSort",
                 sort_delay_per_operation_s=0.0):
    """Simulate the corridor with one controller.

    vehicles  DataFrame of Monte Carlo rows (columns in SIM_COLUMNS)
    start_s / end_s  the measured window (default: the whole hours the arrivals cover)
    drain_s   extra time after end_s to let queued vehicles finish
    recorder  optional trace.TraceRecorder: writes down every queue join, lane change,
              release, and signal change for the visualizer. It never changes the result.
    sorting_algorithm  lane-priority sort used by priority-lane controllers
    sort_delay_per_operation_s  optional modeled delay per comparison or list write
    """
    if not math.isfinite(sort_delay_per_operation_s) or sort_delay_per_operation_s < 0:
        raise ValueError("sort_delay_per_operation_s must be a finite non-negative number")
    try:
        sorter = SORTING_ALGORITHMS[sorting_algorithm]
    except KeyError:
        raise ValueError(f"Unknown sorting algorithm {sorting_algorithm!r}; "
                         f"choose from {', '.join(SORTING_ALGORITHMS)}") from None
    if sort_delay_per_operation_s and sorting_algorithm == "Timsort":
        raise ValueError("Modeled sort delay is available for HeapSort and QuickSort only")
    controllers = [CONTROLLERS[controller](k) for k in range(cfg.N_INTERSECTIONS)]
    sample_callback = getattr(recorder, "sorting_input", None)
    corridor = [Intersection(k, controllers[0].uses_priority_lanes, sorter,
                             sort_delay_per_operation_s, sample_callback)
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
    time_step_s = 0.1 if sort_delay_per_operation_s else 1.0
    t = float(start_s)
    t_stop = int(end_s) + drain_s

    def release(x, lane, vehicle, tick):
        nonlocal in_system, seq
        lane.next_release = tick + headway
        waited = tick - vehicle.queued_at
        vehicle.wait += waited
        if waited > stop_threshold:
            vehicle.stops += 1
        if vehicle.emergency:
            x.emergency.clear(vehicle.vid)
        if recorder is not None:
            recorder.released(vehicle, x.index, tick)
        if vehicle.approach == MAIN and x.index < last:
            eta = tick + spacing[x.index] / vehicle.speed_mps
            heapq.heappush(transit, (eta, seq, vehicle, x.index + 1))
            seq += 1
            if vehicle.emergency:
                corridor[x.index + 1].emergency.push(eta, vehicle.vid, MAIN)
        else:
            vehicle.finished = tick
            in_system -= 1

    def clear_center_lane_transit(emergency, now):
        if not emergency.emergency or emergency.approach != MAIN:
            return
        center = cfg.MAIN_LANES // 2
        for eta, _, vehicle, next_light in transit:
            if eta <= now or vehicle.emergency or vehicle.approach != MAIN:
                continue
            if vehicle.lane != center:
                continue
            target = corridor[next_light]._neighbor_lane(MAIN, center)
            if target is None:
                continue
            source_light = next_light - 1
            vehicle.lane = target
            corridor[source_light].yielding_lane_changes += 1
            emergency.emergency_ready_at = max(
                emergency.emergency_ready_at, now + cfg.LANE_CHANGE_S)
            if recorder is not None:
                recorder.lane_changed(vehicle, source_light, center, target, now,
                                      update_hop_lane=False)

    while t < t_stop:
        while pending and pending[0].arrival <= t:                  # 1a. new arrivals
            v = pending.popleft()
            emergency_lane = None
            if v.emergency and v.approach == MAIN:
                emergency_lane = cfg.MAIN_LANES // 2
                # Model avenue emergencies entering in the center lane, not merging through queued cars.
                v.lane = emergency_lane
            route_from = corridor[v.entry].enqueue(
                v, v.arrival, t, recorder, target_lane=emergency_lane)
            clear_center_lane_transit(v, t)
            in_system += 1
            if recorder is not None:
                recorder.queued(v, v.entry, v.arrival, lane=route_from)
                if route_from is not None:
                    recorder.lane_changed(v, v.entry, route_from, v.lane, v.arrival)
        while transit and transit[0][0] <= t:                       # 1b. arrivals from upstream
            eta, _, v, k = heapq.heappop(transit)
            emergency_lane = None
            if v.emergency and v.approach == MAIN:
                emergency_lane = cfg.MAIN_LANES // 2
                v.lane = emergency_lane
            route_from = corridor[k].enqueue(
                v, eta, t, recorder, target_lane=emergency_lane)
            clear_center_lane_transit(v, t)
            if recorder is not None:
                recorder.queued(v, k, eta, lane=route_from)
                if route_from is not None:
                    recorder.lane_changed(v, k, route_from, v.lane, eta)
        for x, ctrl in pairs:
            ctrl.update(t)                                          # 2. signals
            signal = x.signal
            yielding_approach = None
            emergency = None
            if t < x.emergency_clear_until:
                yielding_approach = CROSS if x.clearing_approach == MAIN else MAIN
            else:
                emergency = x.ready_emergency()
            if emergency is not None:
                emergency_approach, emergency_lane, vehicle = emergency
                yielding_approach = CROSS if emergency_approach == MAIN else MAIN
                if (emergency_lane.next_release <= t and vehicle.emergency_ready_at <= t
                        and emergency_lane.sort_ready_at <= t):
                    emergency_lane.remove(vehicle)
                    x.emergency_clear_until = t + cfg.EMERGENCY_CROSSING_S
                    x.clearing_approach = emergency_approach
                    x.clearing_lane = vehicle.lane
                    release(x, emergency_lane, vehicle, t)
            x.signal = signal
            if recorder is not None:
                recorder.signal(x.index, t, signal, ctrl.preempting)
            if signal is None or signal == yielding_approach:
                continue
            for lane in x.lanes[signal]:                            # 3. discharge
                if any(vehicle.emergency for vehicle in lane.queue):
                    continue
                if lane.queue and lane.next_release <= t and lane.sort_ready_at <= t:
                    v = lane.pop()
                    release(x, lane, v, t)
        t += time_step_s
        if t >= end_s and in_system == 0 and not pending:
            break

    metrics = _metrics(fleet, corridor, controllers, start_s, end_s)
    metrics["runtime_s"] = time.perf_counter() - started
    metrics["sorting_time_s"] = sum(
        lane.sorting_time_s
        for intersection in corridor
        for approach_lanes in intersection.lanes.values()
        for lane in approach_lanes
        if isinstance(lane, PriorityLane)
    )
    metrics["modeled_sort_delay_s"] = sum(
        lane.modeled_sort_delay_s
        for intersection in corridor
        for approach_lanes in intersection.lanes.values()
        for lane in approach_lanes
        if isinstance(lane, PriorityLane)
    )
    metrics["sorting_operations"] = sum(
        lane.sorting_operations
        for intersection in corridor
        for approach_lanes in intersection.lanes.values()
        for lane in approach_lanes
        if isinstance(lane, PriorityLane)
    )
    sorting_calls = sum(
        lane.sort_count
        for intersection in corridor
        for approach_lanes in intersection.lanes.values()
        for lane in approach_lanes
        if isinstance(lane, PriorityLane)
    )
    metrics["modeled_sort_delay_per_sort_s"] = (
        metrics["modeled_sort_delay_s"] / sorting_calls if sorting_calls else 0.0)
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
        "yielding_lane_changes": sum(x.yielding_lane_changes for x in corridor),
    }


def wait_by_hour(result):
    """Average wait per vehicle by hour of arrival (finished vehicles only)."""
    done = result.vehicles[result.vehicles["finished_s"].notna()]
    hour = (done["arrival_s"] // 3600 % 24).astype(int)
    table = done.groupby(hour)["wait_s"].mean().rename("avg_wait_s").reset_index()
    table = table.rename(columns={"arrival_s": "hour"})
    table.insert(0, "controller", result.controller)
    return table
