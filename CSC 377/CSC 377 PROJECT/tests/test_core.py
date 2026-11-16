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
from corridor.queues import EmergencyHeap, PriorityLane  # noqa: E402
from corridor.sorting import heapsort, quicksort, timsort  # noqa: E402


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


class QueueTests(unittest.TestCase):
    @staticmethod
    def car(vid, queued_at, emergency=False):
        return SimpleNamespace(vid=vid, queued_at=queued_at, emergency=emergency)

    def test_priority_lane_serves_emergency_first_then_longest_wait(self):
        lane = PriorityLane()
        for car in (self.car(1, 0.0), self.car(2, 5.0), self.car(3, 9.0, emergency=True)):
            lane.push(car, now=10.0)
        self.assertEqual([lane.pop().vid for _ in range(3)], [3, 1, 2])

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

    def test_preemption_cuts_emergency_wait(self):
        traffic = monte_carlo.generate_window(6, 18, seed=5, pools=fake_pools())
        self.assertGreater(traffic["is_emergency"].sum(), 5)
        fixed = simulation.run_corridor(traffic, "Fixed (baseline)").metrics
        adaptive = simulation.run_corridor(traffic, "Adaptive + green wave").metrics
        self.assertLess(adaptive["emergency_avg_wait_s"], fixed["emergency_avg_wait_s"])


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
            for vid, hops in recorder.hops.items():
                v = recorder.vehicles[vid]
                lights = [h[0] for h in hops]
                expected = list(range(v.entry, config.N_INTERSECTIONS)) if v.approach == "main" else [v.entry]
                self.assertEqual(lights, expected, name)
                times = [t for _, joined, released in hops for t in (joined, released)]
                self.assertEqual(times, sorted(times), name)          # join <= release <= next join
                self.assertAlmostEqual(sum(r - j for _, j, r in hops), waits[vid], places=6)
                for light, _, released in hops:
                    ticks, states = changes[light]
                    state = states[bisect_right(ticks, released) - 1]
                    self.assertEqual(state, v.approach, f"{name}: vehicle {vid} crossed on red")
                    releases[(light, v.approach, v.lane)].append(released)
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


if __name__ == "__main__":
    unittest.main()
