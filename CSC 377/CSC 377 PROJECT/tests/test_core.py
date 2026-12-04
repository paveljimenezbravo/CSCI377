"""
Correctness checks for the core pieces. They use a tiny fake calibration
table, so they run without the data files. From the project folder:

    python -m unittest discover -s tests -v
"""
import json
import random
import sys
import unittest
from bisect import bisect_right
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd  # noqa: E402

from corridor import benchmarks, config, monte_carlo, simulation, trace  # noqa: E402
from corridor.data_pipeline import HOUR_COLS, normalize_street, split_direction  # noqa: E402
from corridor.queues import EmergencyHeap, FifoLane, PriorityLane  # noqa: E402
from corridor.sorting import SORTING_ALGORITHMS, SortMetrics, heapsort, quicksort, timsort  # noqa: E402


def fake_pools():
    """A stand-in for data/real/corridor_calibration_profiles.csv."""
    profile = [100] * 6 + [600] * 4 + [400] * 5 + [700] * 4 + [300] * 5     # 24 hours
    rows = []
    for role, scale in (("main", 2.0), ("cross", 0.5)):
        for weekend in (0, 1):
            row = {"role": role, "segment_id": 1 if role == "main" else 2,
                   "date": "2019-01-01", "is_weekend": weekend}
            row.update({col: value * scale for col, value in zip(HOUR_COLS, profile)})
            rows.append(row)
    return pd.DataFrame(rows)


class SortingTests(unittest.TestCase):
    CASES = [[], [1], [2, 1], list(range(50)), list(range(50, 0, -1)), [5] * 20,
             [random.Random(i).randint(0, 30) for i in range(300)]]

    def test_every_sort_matches_sorted(self):
        for fn in (heapsort, quicksort, timsort):
            for case in self.CASES:
                data = list(case)
                fn(data)
                self.assertEqual(data, sorted(case), f"{fn.__name__} failed on {case[:8]}...")

    def test_sorts_order_priority_tuples(self):
        rng = random.Random(1)
        items = [(round(rng.random() * 100, 3), i) for i in range(5000)]
        for fn in (heapsort, quicksort):
            data = list(items)
            fn(data)
            self.assertEqual(data, sorted(items))

    def test_instrumented_sorts_report_operations_and_steps(self):
        source = [(key, vid) for key, vid in ((5, 1), (2, 2), (8, 3), (1, 4), (6, 5), (3, 6))]
        expected = sorted(source)
        for sorter in (heapsort, quicksort):
            data = list(source)
            stats = SortMetrics()
            frames = []
            sorter(data, stats=stats, observer=lambda values, action, details:
                   frames.append((action, list(values), details)), rng=random.Random(12))
            self.assertEqual(data, expected)
            self.assertGreater(stats.comparisons, 0)
            self.assertGreater(stats.writes, 0)
            self.assertTrue(frames)
            self.assertEqual(frames[0][0], "start")


class QueueTests(unittest.TestCase):
    @staticmethod
    def car(vid, queued_at, emergency=False):
        return SimpleNamespace(vid=vid, queued_at=queued_at, emergency=emergency)

    def test_priority_lane_serves_emergency_first_then_longest_wait(self):
        lane = PriorityLane()
        for car in (self.car(1, 0.0), self.car(2, 5.0), self.car(3, 9.0, emergency=True)):
            lane.push(car, now=10.0)
        self.assertEqual([lane.pop().vid for _ in range(3)], [3, 1, 2])

    def test_fifo_lane_places_emergency_ahead_of_ordinary_queue(self):
        lane = FifoLane()
        lane.push(self.car(1, 0.0), now=1.0)
        lane.push(self.car(2, 0.5), now=1.0)
        lane.push_emergency(self.car(3, 1.0, emergency=True), now=1.0)
        self.assertEqual([lane.pop().vid for _ in range(3)], [3, 1, 2])

    def test_intersection_can_release_emergency_behind_a_sorted_car(self):
        intersection = simulation.Intersection(0, True, heapsort)
        lane = intersection.lanes[simulation.MAIN][0]
        ordinary = self.car(1, 0.0)
        emergency = self.car(2, 1.0, emergency=True)
        lane.push(ordinary, now=1000.0)
        lane.queue.append(emergency)

        selected = intersection.ready_emergency()

        self.assertIs(selected[2], emergency)
        lane.remove(selected[2])
        self.assertEqual(lane.pop().vid, ordinary.vid)

    def test_each_sorting_algorithm_preserves_priority_order(self):
        for sorter in SORTING_ALGORITHMS.values():
            lane = PriorityLane(sorter)
            for car in (self.car(1, 0.0), self.car(2, 5.0), self.car(3, 9.0, emergency=True)):
                lane.push(car, now=10.0)
            lane.reorder(now=10.0)
            self.assertEqual([lane.pop().vid for _ in range(3)], [3, 1, 2])

    def test_priority_lane_tracks_modeled_sorting_delay(self):
        lane = PriorityLane(sort_delay_per_operation_s=0.01)
        for vid, queued_at in ((1, 0), (2, 1), (3, 2), (4, 3), (5, 4), (6, 5)):
            lane.push(self.car(vid, queued_at), now=10.0)

        lane.reorder(now=10.0)

        self.assertGreater(lane.sort_ready_at, 10.0)
        self.assertAlmostEqual(lane.modeled_sort_delay_s,
                               lane.sorting_operations * 0.01)

    def test_emergency_heap_root_is_earliest_eta_with_lazy_removal(self):
        heap = EmergencyHeap()
        heap.push(30.0, 7, "main")
        heap.push(12.0, 8, "cross")
        heap.push(20.0, 9, "main")
        self.assertEqual(heap.peek()[1], 8)
        heap.clear(8)
        self.assertEqual(heap.peek()[1], 9)
        self.assertEqual(len(heap), 2)


class SearchTests(unittest.TestCase):
    def test_binary_and_linear_search_find_every_id(self):
        ids = random.Random(3).sample(range(10**6), 1000)
        ordered = sorted(ids)
        for target in ids[:200]:
            self.assertEqual(ordered[benchmarks.binary_search(ordered, target)], target)
            self.assertEqual(ids[benchmarks.linear_search(ids, target)], target)
        self.assertEqual(benchmarks.binary_search(ordered, -5), -1)
        self.assertEqual(benchmarks.linear_search(ids, -5), -1)


class DataPipelineTests(unittest.TestCase):
    def test_normalize_street(self):
        self.assertEqual(normalize_street("3rd Avenue"), "3 AVENUE")
        self.assertEqual(normalize_street("3 AVE"), "3 AVENUE")
        self.assertEqual(normalize_street("E 57 ST"), "EAST 57 STREET")
        self.assertEqual(normalize_street("ST NICHOLAS AVE"), "ST NICHOLAS AVENUE")
        self.assertEqual(normalize_street(None), "")

    def test_split_direction(self):
        self.assertEqual(split_direction("NB - SER"), ("NB", "SERVICE"))
        self.assertEqual(split_direction("WB-MR"), ("WB", "MAIN"))
        self.assertEqual(split_direction("EB"), ("EB", ""))


class GeneratorAndSimulationTests(unittest.TestCase):
    def test_generator_returns_exactly_n_valid_vehicles(self):
        vehicles = monte_carlo.generate_vehicles(5000, seed=1, pools=fake_pools())
        self.assertEqual(len(vehicles), 5000)
        self.assertEqual(list(vehicles.columns), monte_carlo.VEHICLE_COLUMNS)
        self.assertTrue(vehicles["sim_time_s"].is_monotonic_increasing)
        self.assertTrue(vehicles["vehicle_id"].is_unique)
        self.assertTrue(vehicles["velocity_mph"].between(8, 45).all())
        avenue = vehicles[vehicles["approach"] == "main"]
        self.assertTrue(avenue["lane"].between(1, 3).all())

    def test_generator_is_reproducible(self):
        first = monte_carlo.generate_vehicles(2000, seed=7, pools=fake_pools())
        second = monte_carlo.generate_vehicles(2000, seed=7, pools=fake_pools())
        pd.testing.assert_frame_equal(first, second)

    def test_every_controller_clears_the_corridor(self):
        rush = monte_carlo.generate_window(7, 9, seed=3, pools=fake_pools())
        for name in simulation.CONTROLLERS:
            metrics = simulation.run_corridor(rush, name).metrics
            self.assertEqual(metrics["completed"], metrics["vehicles"], name)
            self.assertGreaterEqual(metrics["avg_wait_s"], 0.0, name)

    def test_adaptive_signal_controller_does_not_preempt_for_emergencies(self):
        traffic = monte_carlo.generate_window(6, 18, seed=5, pools=fake_pools())
        self.assertGreater(traffic["is_emergency"].sum(), 5)
        adaptive = simulation.run_corridor(traffic, "Adaptive + green wave").metrics
        self.assertEqual(adaptive["preemptions"], 0)

    def test_simulation_applies_requested_sort_delay(self):
        traffic = pd.DataFrame([
            [vid, 0.0, 0, "cross", 1, 20.0 + vid / 10, 0, "off_peak"]
            for vid in range(1, 31)
        ], columns=simulation.SIM_COLUMNS)

        results = {
            name: simulation.run_corridor(
                traffic, "Adaptive (greedy only)", start_s=0, end_s=120, drain_s=240,
                sorting_algorithm=name, sort_delay_per_operation_s=0.01,
            )
            for name in ("HeapSort", "QuickSort")
        }

        for result in results.values():
            self.assertGreater(result.metrics["sorting_operations"], 0)
            self.assertGreater(result.metrics["modeled_sort_delay_s"], 0)
        self.assertNotEqual(results["HeapSort"].metrics["avg_wait_s"],
                            results["QuickSort"].metrics["avg_wait_s"])

    def test_simulation_rejects_invalid_sort_delay(self):
        traffic = pd.DataFrame([
            [1, 0.0, 0, "main", 1, 20.0, 0, "off_peak"],
        ], columns=simulation.SIM_COLUMNS)
        with self.assertRaisesRegex(ValueError, "finite non-negative"):
            simulation.run_corridor(traffic, sort_delay_per_operation_s=-0.1)

    def test_queued_cars_yield_to_an_emergency_vehicle_and_trace_the_lane_change(self):
        traffic = pd.DataFrame([
            [1, 0.0, 0, "cross", 1, 20.0, 0, "off_peak"],
            [5, 0.0, 0, "cross", 1, 20.0, 0, "off_peak"],
            [2, 1.0, 0, "cross", 1, 32.0, 1, "off_peak"],
            [3, 0.0, 0, "cross", 2, 20.0, 0, "off_peak"],
        ], columns=simulation.SIM_COLUMNS)
        recorder = trace.TraceRecorder()
        result = simulation.run_corridor(traffic, start_s=0, end_s=30, drain_s=120,
                                         recorder=recorder)

        self.assertEqual(result.metrics["yielding_lane_changes"], 2)
        self.assertEqual(recorder.hops[1][0][3], 1)
        self.assertEqual(recorder.lane_changes[1][0][1:3], [0, 1])
        packed = recorder.pack(0, 30)
        ordinary = next(row for row in packed["vehicles"] if row[0] == 1)
        self.assertEqual(ordinary[8], [1])
        self.assertEqual(ordinary[9][0][1:3], [0, 1])
        self.assertEqual(packed["summary"]["yielding_lane_changes"], 2)

    def test_emergency_crosses_red_while_signal_schedule_stays_green(self):
        traffic = pd.DataFrame([
            [1, 0.0, 0, "cross", 1, 20.0, 0, "off_peak"],
            [2, 0.0, 0, "cross", 1, 20.0, 0, "off_peak"],
            [3, 1.0, 0, "main", 1, 20.0, 0, "off_peak"],
            [4, 1.0, 0, "cross", 1, 32.0, 1, "off_peak"],
        ], columns=simulation.SIM_COLUMNS)
        recorder = trace.TraceRecorder()
        simulation.run_corridor(traffic, "Fixed (baseline)", start_s=0, end_s=20,
                                drain_s=120, recorder=recorder)

        emergency_hop = recorder.hops[4][0]
        self.assertEqual(emergency_hop[3], 0)
        self.assertEqual(recorder.lane_changes[1][0][1:3], [0, 1])
        self.assertEqual(recorder.lane_changes[2][0][1:3], [0, 1])
        self.assertGreaterEqual(emergency_hop[2], 1 + config.LANE_CHANGE_S)
        self.assertEqual(emergency_hop[2], 3)
        self.assertEqual(recorder.hops[3][0][2], 4)
        signal_changes = recorder.signals[0]
        states_during_crossing = [state for tick, state in signal_changes if tick <= 4]
        self.assertTrue(states_during_crossing)
        self.assertTrue(all(state == simulation.MAIN for state in states_during_crossing))

    def test_avenue_emergency_uses_center_lane_and_cars_yield(self):
        traffic = pd.DataFrame([
            [1, 1.0, 0, "main", 2, 20.0, 0, "off_peak"],
            [2, 1.0, 0, "main", 1, 32.0, 1, "off_peak"],
            [3, 1.0, 0, "main", 2, 20.0, 0, "off_peak"],
        ], columns=simulation.SIM_COLUMNS)
        recorder = trace.TraceRecorder()
        result = simulation.run_corridor(traffic, start_s=0, end_s=30, drain_s=120,
                                         recorder=recorder)

        emergency_hops = recorder.hops[2]
        self.assertTrue(emergency_hops)
        self.assertTrue(all(hop[3] == config.MAIN_LANES // 2 for hop in emergency_hops))
        self.assertNotIn(2, recorder.lane_changes)
        self.assertEqual(result.metrics["yielding_lane_changes"], 2)
        self.assertEqual(recorder.lane_changes[1][0][1:3], [1, 0])
        self.assertEqual(recorder.lane_changes[3][0][1:3], [1, 2])

    def test_avenue_emergency_clears_center_lane_cars_already_in_transit(self):
        traffic = pd.DataFrame([
            [1, 0.0, 0, "main", 2, 20.0, 0, "off_peak"],
            [2, 1.0, 0, "main", 1, 32.0, 1, "off_peak"],
        ], columns=simulation.SIM_COLUMNS)
        recorder = trace.TraceRecorder()
        simulation.run_corridor(traffic, "Fixed (baseline)", start_s=0, end_s=30,
                                drain_s=120, recorder=recorder)

        transit_change = recorder.lane_changes[1][0]
        self.assertEqual(transit_change[0:3], [0, 1, 0])
        self.assertEqual(transit_change[3], 1.0)
        self.assertEqual(recorder.hops[1][0][3], 1)
        self.assertGreaterEqual(recorder.hops[2][0][2], 1 + config.LANE_CHANGE_S)
        self.assertEqual(recorder.hops[1][1][3], 0)

    def test_nonconflicting_green_traffic_continues_during_emergency_crossing(self):
        traffic = pd.DataFrame([
            [1, 1.0, 0, "main", 1, 20.0, 0, "off_peak"],
            [2, 1.0, 0, "main", 2, 32.0, 1, "off_peak"],
        ], columns=simulation.SIM_COLUMNS)
        recorder = trace.TraceRecorder()
        simulation.run_corridor(traffic, "Fixed (baseline)", start_s=0, end_s=10,
                                drain_s=120, recorder=recorder)

        self.assertEqual(recorder.hops[1][0][2], 1)
        self.assertEqual(recorder.hops[2][0][2], 1)
        self.assertEqual([change for change in recorder.signals[0] if change[0] <= 2],
                         [(0, simulation.MAIN)])


class VisualizerTraceTests(unittest.TestCase):
    """The visualizer only replays recordings, so a recording must match its simulation."""

    def test_recording_matches_the_simulation(self):
        traffic = monte_carlo.generate_window(7, 9, seed=11, pools=fake_pools())
        for name in simulation.CONTROLLERS:
            recorder = trace.TraceRecorder()
            result = simulation.run_corridor(traffic, name, recorder=recorder)
            waits = dict(zip(result.vehicles["vehicle_id"], result.vehicles["wait_s"]))
            self.assertEqual(len(recorder.hops), len(waits), name)
            changes = [([c[0] for c in light], [c[1] for c in light]) for light in recorder.signals]
            releases = defaultdict(list)
            crossings = defaultdict(list)
            for vid, hops in recorder.hops.items():
                v = recorder.vehicles[vid]
                lights = [h[0] for h in hops]
                expected = list(range(v.entry, config.N_INTERSECTIONS)) if v.approach == "main" else [v.entry]
                self.assertEqual(lights, expected, name)
                times = [t for _, joined, released, _ in hops for t in (joined, released)]
                self.assertEqual(times, sorted(times), name)          # join <= release <= next join
                self.assertAlmostEqual(sum(r - j for _, j, r, _ in hops), waits[vid], places=6)
                for light, _, released, lane in hops:
                    ticks, states = changes[light]
                    state = states[bisect_right(ticks, released) - 1]
                    if not v.emergency:
                        self.assertEqual(state, v.approach, f"{name}: vehicle {vid} crossed on red")
                    crossings[(light, released)].append((v.emergency, state))
                    releases[(light, v.approach, lane)].append(released)
            for crossing in crossings.values():
                if any(emergency and state is None for emergency, state in crossing):
                    self.assertEqual(len(crossing), 1, f"{name}: traffic did not yield during emergency crossing")
            for lane_releases in releases.values():                    # saturation headway
                lane_releases.sort()
                gaps = [b - a for a, b in zip(lane_releases, lane_releases[1:])]
                self.assertGreaterEqual(min(gaps, default=config.SAT_HEADWAY_S), config.SAT_HEADWAY_S)

    def test_packed_window_is_complete_and_json_ready(self):
        traffic = monte_carlo.generate_window(7, 9, seed=11, pools=fake_pools())
        recorder = trace.TraceRecorder()
        simulation.run_corridor(traffic, "Adaptive + green wave", recorder=recorder)
        start, end = 7.5 * 3600, 8 * 3600
        packed = recorder.pack(start, end)
        json.dumps(packed)
        arrived = int(((traffic["sim_time_s"] >= start) & (traffic["sim_time_s"] < end)).sum())
        self.assertEqual(packed["summary"]["arrivals"], arrived)
        self.assertEqual(len(packed["waiting"]), end - start)
        self.assertEqual(len(packed["signals"]), config.N_INTERSECTIONS)
        self.assertTrue(all(light[0][0] <= -3000 for light in packed["signals"]))   # state known from the start

    def test_packed_window_keeps_unfinished_vehicles_and_counts_all_arrivals(self):
        recorder = trace.TraceRecorder()
        completed = SimpleNamespace(vid=1, approach=simulation.MAIN, emergency=False,
                                    lane=0, speed_mps=10.0)
        unfinished = SimpleNamespace(vid=2, approach=simulation.MAIN, emergency=False,
                                     lane=1, speed_mps=10.0)
        recorder.queued(completed, 0, 10.0)
        recorder.released(completed, 0, 12.0)
        recorder.queued(unfinished, 0, 15.0)

        packed = recorder.pack(0, 30)

        self.assertEqual(packed["summary"]["arrivals"], 2)
        self.assertEqual(packed["summary"]["completed_arrivals"], 1)
        self.assertEqual(packed["summary"]["avg_wait_s"], 2.0)
        self.assertEqual(packed["summary"]["finished_in_window"], 1)
        self.assertEqual(len(packed["vehicles"]), 2)
        queued_vehicle = next(row for row in packed["vehicles"] if row[0] == 2)
        self.assertGreater(queued_vehicle[7][-1], 30 * 10)
        self.assertEqual(packed["waiting"][15], 1)

    def test_sorting_demo_records_distinct_steps_with_same_final_order(self):
        recorder = trace.TraceRecorder()
        sample = [(float(key), vid, object()) for key, vid in
                  ((5, 1), (2, 2), (8, 3), (1, 4), (6, 5), (3, 6))]
        self.assertTrue(recorder.sorting_input(sample))
        demo = trace._sorting_demo(recorder.sorting_sample)
        heap = demo["algorithms"]["HeapSort"]
        quick = demo["algorithms"]["QuickSort"]
        heap_final = heap["frames"][-1]["order"]
        quick_final = quick["frames"][-1]["order"]
        self.assertEqual(heap_final, quick_final)
        self.assertNotEqual(heap["frames"], quick["frames"])
        json.dumps(demo)

    def test_visualizer_geometry_uses_3rd_avenue_label(self):
        self.assertEqual(trace.geometry()["main_road_label"], "3rd Ave")


if __name__ == "__main__":
    unittest.main()
