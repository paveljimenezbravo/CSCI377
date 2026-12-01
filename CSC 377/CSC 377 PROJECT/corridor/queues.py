"""
Queue classes used at each intersection.

FifoLane       baseline lane: first come, first served (collections.deque)
PriorityLane   adaptive lane: HeapSort re-orders the waiting vehicles by
               priority = cumulative wait + emergency weight   (PDF algorithm 1)
EmergencyHeap  binary min-heap of approaching emergency vehicles keyed by
               ETA; the controller peeks at the root every tick (PDF algorithm 3)
"""
import heapq
import random
import time
from collections import deque

from .config import EMERGENCY_WEIGHT_S
from .sorting import SortMetrics, heapsort


class FifoLane:
    """A traffic lane where vehicles leave in the order they arrived."""

    __slots__ = ("queue", "next_release", "sort_ready_at")

    def __init__(self):
        self.queue = deque()
        self.next_release = 0.0     # earliest time the next vehicle may cross (saturation headway)
        self.sort_ready_at = 0.0

    def __len__(self):
        return len(self.queue)

    def push(self, vehicle, now):
        self.queue.append(vehicle)

    def push_emergency(self, vehicle, now):
        index = 0
        while index < len(self.queue) and self.queue[index].emergency:
            index += 1
        self.queue.insert(index, vehicle)

    def pop(self):
        return self.queue.popleft()

    def remove(self, vehicle):
        self.queue.remove(vehicle)

    def reorder(self, now):
        """A FIFO lane never re-orders."""

    def total_wait(self, now):
        """Sum of waits = vehicle count x mean wait (the greedy controller's weight)."""
        return sum(now - v.queued_at for v in self.queue)

    def oldest_wait(self, now):
        return max((now - v.queued_at for v in self.queue), default=0.0)


class PriorityLane(FifoLane):
    """A lane whose waiting vehicles are re-ordered by priority."""

    __slots__ = ("sorter", "sorting_time_s", "sorting_operations", "modeled_sort_delay_s",
                 "sort_count", "sort_delay_per_operation_s", "sort_sample_callback",
                 "sort_rng")

    def __init__(self, sorter=heapsort, sort_delay_per_operation_s=0.0,
                 sort_sample_callback=None, sort_seed=0):
        super().__init__()
        self.sorter = sorter
        self.sorting_time_s = 0.0
        self.sorting_operations = 0
        self.modeled_sort_delay_s = 0.0
        self.sort_count = 0
        self.sort_delay_per_operation_s = sort_delay_per_operation_s
        self.sort_sample_callback = sort_sample_callback
        self.sort_rng = random.Random(sort_seed)

    def push(self, vehicle, now):
        self.queue.append(vehicle)
        if vehicle.emergency:           # an emergency vehicle moves up immediately
            self.reorder(now)

    def push_emergency(self, vehicle, now):
        self.push(vehicle, now)

    def reorder(self, now):
        """Sort the waiting vehicles, highest priority first, with the selected algorithm.

        priority = seconds waited so far (+ EMERGENCY_WEIGHT_S for emergency vehicles)

        Ordinary cars all age at the same rate, so among themselves they keep
        first-come-first-served order; emergency vehicles jump ahead, and the
        wait term guarantees nobody starves behind a stream of them.
        The controller calls this whenever a lane's light turns green.
        """
        if len(self.queue) < 2:
            return
        keyed = [(-(now - v.queued_at + (EMERGENCY_WEIGHT_S if v.emergency else 0.0)), v.vid, v)
                 for v in self.queue]
        if self.sort_sample_callback is not None and len(keyed) >= 6:
            if self.sort_sample_callback(keyed):
                self.sort_sample_callback = None
        stats = SortMetrics()
        started = time.perf_counter()
        self.sorter(keyed, stats=stats, rng=self.sort_rng)
        self.sorting_time_s += time.perf_counter() - started
        self.sorting_operations += stats.operations
        self.sort_count += 1
        delay = stats.operations * self.sort_delay_per_operation_s
        self.modeled_sort_delay_s += delay
        self.sort_ready_at = max(now, self.sort_ready_at) + delay
        self.queue = deque(item[2] for item in keyed)


class EmergencyHeap:
    """Min-heap of (eta, vehicle_id, approach) for emergency vehicles heading to one light.

    push   O(log n)   when a vehicle announces itself (telemetry)
    peek   O(1)       the controller checks the root on every tick
    clear  O(1)       marks a vehicle as through; its entry is popped lazily the
                      next time it reaches the root (O(log n) extract)
    """

    __slots__ = ("_heap", "_cleared")

    def __init__(self):
        self._heap = []
        self._cleared = set()

    def __len__(self):
        return sum(1 for _, vid, _ in self._heap if vid not in self._cleared)

    def push(self, eta, vehicle_id, approach):
        heapq.heappush(self._heap, (eta, vehicle_id, approach))

    def clear(self, vehicle_id):
        self._cleared.add(vehicle_id)

    def peek(self):
        """Earliest-arriving emergency vehicle still approaching, or None."""
        heap = self._heap
        while heap and heap[0][1] in self._cleared:
            self._cleared.discard(heapq.heappop(heap)[1])
        return heap[0] if heap else None
