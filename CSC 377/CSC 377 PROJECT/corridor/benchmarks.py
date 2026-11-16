"""
Benchmark harness for the "Data Structures & Operations Benchmark" table in the PDF.

Timing rules (the PDF's Timing Methodology):
  * only the operation itself runs inside the timer, time.perf_counter_ns();
  * building test data, copying, printing and file I/O happen outside the timer;
  * every configuration runs BENCH_TRIALS randomized trials and keeps the median.

What is measured:
  sort    total time to sort n records (ms), for random / sorted / reversed input
  insert  average time of ONE insert into a structure already holding n items (ns)
  delete  average time of ONE delete from a structure holding n items (ns)
  search  average time of ONE lookup among n items (ns)

Why per-operation timing for insert / delete / search: the PDF's Big-O column
is per operation (O(1) vs O(log n) vs O(n)), and timing a fixed batch of
operations keeps the O(n) structures practical at n = 1,000,000 (filling a
sorted list with 10^6 bisect.insort calls would shift about 10^12 items).

Records are real rows of the Monte Carlo dataset reduced to the tuple
(priority, vehicle_id), where priority = seconds waited at a snapshot time plus
the emergency weight - the same key the adaptive controller sorts lanes by.
"""
import bisect
import heapq
import random
import statistics
import time
from collections import deque

from . import config
from .sorting import heapsort, quicksort, timsort

SORTS = (("HeapSort", heapsort), ("QuickSort", quicksort), ("Timsort", timsort))


def benchmark(fn, data, runs=5):
    """The timing function from the project PDF: median of `runs` runs, in milliseconds."""
    times = []
    for _ in range(runs):
        copy = list(data)                      # fresh copy so each run sorts unsorted data (not timed)
        start = time.perf_counter_ns()         # start high-resolution timer
        fn(copy)                               # run the sort being tested
        times.append(time.perf_counter_ns() - start)
    return statistics.median(times) / 1e6      # median of runs, converted ns -> ms


def priority_records(vehicles, snapshot_s=None):
    """Monte Carlo rows -> (priority, vehicle_id) tuples, the key lanes are sorted by.

    priority = seconds waited at the snapshot time (+ EMERGENCY_WEIGHT_S if emergency).
    """
    arrival = vehicles["sim_time_s"].to_numpy()
    snapshot = arrival.max() if snapshot_s is None else snapshot_s
    priority = (snapshot - arrival) + config.EMERGENCY_WEIGHT_S * vehicles["is_emergency"].to_numpy()
    return list(zip(priority.round(3).tolist(), vehicles["vehicle_id"].tolist()))


def binary_search(sorted_items, target):
    """Index of target in a sorted list, or -1. O(log n)."""
    i = bisect.bisect_left(sorted_items, target)
    return i if i < len(sorted_items) and sorted_items[i] == target else -1


def linear_search(items, target):
    """Index of target found by scanning left to right, or -1. O(n)."""
    try:
        return items.index(target)
    except ValueError:
        return -1


# ---------------------------------------------------------------------------
# Timed batches. Each is one tight loop making one C-level call per operation,
# so loop overhead is identical for every structure being compared.
# ---------------------------------------------------------------------------
def _append_all(lst, items):
    append = lst.append
    for item in items:
        append(item)


def _heappush_all(heap, items):
    push = heapq.heappush
    for item in items:
        push(heap, item)


def _insort_all(sorted_list, items):
    insort = bisect.insort
    for item in items:
        insort(sorted_list, item)


def _pop_front_all(lst, count):
    pop = lst.pop
    for _ in range(count):
        pop(0)


def _popleft_all(queue, count):
    popleft = queue.popleft
    for _ in range(count):
        popleft()


def _heappop_all(heap, count):
    pop = heapq.heappop
    for _ in range(count):
        pop(heap)


def _dict_lookup_all(table, targets):
    for target in targets:
        table[target]


def _binary_search_all(sorted_ids, targets):
    find = bisect.bisect_left
    for target in targets:
        find(sorted_ids, target)


def _linear_scan_all(ids, targets):
    index = ids.index
    for target in targets:
        index(target)


def _heap_of(items):
    heap = list(items)
    heapq.heapify(heap)
    return heap


def _index_of(ids):
    return {vid: i for i, vid in enumerate(ids)}


# (name, Big-O per operation, build the structure - untimed, timed batch)
INSERT = (("list.append", "O(1)", list, _append_all),
          ("heapq.heappush", "O(log n)", _heap_of, _heappush_all),
          ("bisect.insort", "O(n)", sorted, _insort_all))
DELETE = (("list.pop(0)", "O(n)", list, _pop_front_all),
          ("deque.popleft", "O(1)", deque, _popleft_all),
          ("heapq.heappop", "O(log n)", _heap_of, _heappop_all))
SEARCH = (("dict lookup", "O(1)", _index_of, _dict_lookup_all),
          ("binary search", "O(log n)", sorted, _binary_search_all),
          ("linear scan", "O(n)", list, _linear_scan_all))
SORT = tuple((name, "O(n log n)", None, fn) for name, fn in SORTS)


# ---------------------------------------------------------------------------
# One randomized trial of each operation
# ---------------------------------------------------------------------------
def _arrange(items, order):
    """random -> as sampled (already shuffled); sorted / reversed -> sorted copies."""
    if order == "random":
        return list(items)
    return sorted(items, reverse=(order == "reversed"))


def _sample(records, n, rng):
    """A fresh random sample per trial (all records, reshuffled, when n = len(records))."""
    if n >= len(records):
        sample = list(records)
        rng.shuffle(sample)
        return sample
    return rng.sample(records, n)


def _ops_for(n):
    """Operations timed per trial: at most BENCH_OPS and at most 10% of n (n barely changes)."""
    return max(1, min(config.BENCH_OPS, n // 10))


def _timed(run, structure, batch):
    start = time.perf_counter_ns()
    run(structure, batch)
    return time.perf_counter_ns() - start


def _settle(structure):
    """Give a freshly built list its normal spare capacity before timing inserts.

    list(...), sorted(...) and heapify leave a list with exactly n slots, so the very
    first append copies all n items into a bigger block: a one-off O(n) cost that a
    batch of 1,000 inserts cannot amortize (it showed up as ~1,300 ns per append at
    n = 1,000,000). One untimed append + pop triggers that growth (Python adds about
    n/8 spare slots) and leaves the contents unchanged, so the timer measures the
    steady-state cost. This is exactly why append is "O(1) amortized".
    """
    if isinstance(structure, list) and structure:
        structure.append(structure[-1])
        structure.pop()
    return structure


def _sort_trial(sample, order, rng):
    data = _arrange(sample, order)
    expected = sorted(data)
    result = {}
    for name, fn in SORTS:
        copy = list(data)                                  # not timed
        start = time.perf_counter_ns()
        fn(copy)
        result[name] = (time.perf_counter_ns() - start) / 1e6
        if copy != expected:                               # checked outside the timer
            raise AssertionError(f"{name} produced a wrong order")
    return result


def _insert_trial(sample, order, rng):
    count = _ops_for(len(sample))
    keys = [priority for priority, _ in sample]
    lo, hi = min(keys), max(keys)
    first_new_id = 10**9                                   # IDs no real vehicle has
    if order == "random":
        items = [(rng.uniform(lo, hi), first_new_id + i) for i in range(count)]
    elif order == "sorted":       # each new key is the largest yet -> lands at the end
        items = [(hi + 1 + i, first_new_id + i) for i in range(count)]
    else:                         # each new key is the smallest yet -> lands at the front
        items = [(lo - 1 - i, first_new_id + i) for i in range(count)]
    return {name: _timed(run, _settle(build(sample)), items) / count
            for name, _, build, run in INSERT}


def _delete_trial(sample, order, rng):
    count = _ops_for(len(sample))
    data = _arrange(sample, order)
    return {name: _timed(run, build(data), count) / count for name, _, build, run in DELETE}


def _search_trial(sample, order, rng):
    ids = [vid for _, vid in _arrange(sample, order)]
    targets = rng.sample(ids, _ops_for(len(ids)))
    result = {}
    for name, _, build, run in SEARCH:
        batch = targets[:config.BENCH_LINEAR_SEARCH_OPS] if name == "linear scan" else targets
        result[name] = _timed(run, build(ids), batch) / len(batch)
    return result


OPERATIONS = {   # name -> (structures, trial function, unit)
    "insert": (INSERT, _insert_trial, "ns/op"),
    "delete": (DELETE, _delete_trial, "ns/op"),
    "search": (SEARCH, _search_trial, "ns/op"),
    "sort": (SORT, _sort_trial, "ms"),
}


def run_benchmarks(records, sizes=config.BENCH_SIZES, trials=config.BENCH_TRIALS,
                   orders=config.BENCH_ORDERS, operations=tuple(OPERATIONS),
                   seed=config.BENCH_SEED, log=print):
    """Run the benchmark grid and return one result row (a dict) per configuration."""
    rng = random.Random(seed)
    random.seed(seed)                       # QuickSort draws its pivots from the random module
    rows = []
    for operation in operations:
        structures, trial, unit = OPERATIONS[operation]
        op_orders = ("random",) if operation == "search" else orders   # order can't matter here
        for n in sizes:
            if n > len(records):
                log(f"  skip n={n:,}: only {len(records):,} records available")
                continue
            for order in op_orders:
                measured = {name: [] for name, *_ in structures}
                for _ in range(trials):
                    sample = _sample(records, n, rng)
                    for name, value in trial(sample, order, rng).items():
                        measured[name].append(value)
                for name, big_o, *_ in structures:
                    median = statistics.median(measured[name])
                    rows.append({"operation": operation, "structure": name, "n": n, "order": order,
                                 "trials": trials, "median": median, "unit": unit, "big_o": big_o})
                    log(f"  {operation:<6} {name:<15} n={n:>9,}  {order:<8} {median:14,.2f} {unit}")
    return rows
