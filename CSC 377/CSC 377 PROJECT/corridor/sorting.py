"""
The three sorting algorithms compared in the project.

All three sort a Python list IN PLACE into ascending order using `<`.
Inside the simulation each item is a tuple (-priority, vehicle_id, vehicle):
ascending order = highest priority first, and the unique vehicle_id breaks
ties, so the vehicle object itself is never compared.
"""
import random


def heapsort(a):
    """HeapSort: O(n log n) in every case, O(1) extra memory, not stable.

    Phase 1 turns the list into a max-heap (every parent >= its children).
    Phase 2 repeatedly swaps the largest item (the root, a[0]) to the end of
    the unsorted region, then sifts the new root down to repair the heap.
    """
    n = len(a)
    for root in range(n // 2 - 1, -1, -1):     # phase 1: heapify from the last parent up
        _sift_down(a, root, n)
    for end in range(n - 1, 0, -1):            # phase 2: move the max behind the heap
        a[0], a[end] = a[end], a[0]
        _sift_down(a, 0, end)


def _sift_down(a, root, size):
    """Push a[root] down until it is >= both children (only a[:size] is the heap)."""
    item = a[root]
    child = 2 * root + 1
    while child < size:
        right = child + 1
        if right < size and a[child] < a[right]:
            child = right                       # follow the larger child
        if not item < a[child]:
            break
        a[root] = a[child]                      # move the child up (cheaper than swapping)
        root = child
        child = 2 * root + 1
    a[root] = item


def quicksort(a):
    """QuickSort with a random pivot and an explicit stack instead of recursion.

    Average O(n log n). The worst case is O(n^2), but random pivots make it
    vanishingly unlikely, even on sorted or reversed input. After each
    partition the larger side goes on the stack and the loop continues on the
    smaller side, so the stack never holds more than O(log n) ranges and
    Python's recursion limit never comes into play.

    Uses Lomuto partitioning, which is fine here because every key is unique
    (the vehicle_id breaks ties); with many equal keys a three-way partition
    would be needed to keep O(n log n).
    """
    rand = random.random
    stack = [(0, len(a) - 1)]
    while stack:
        lo, hi = stack.pop()
        while lo < hi:
            p = lo + int(rand() * (hi - lo + 1))   # random pivot index in [lo, hi]
            a[p], a[hi] = a[hi], a[p]              # park the pivot at the end
            pivot = a[hi]
            i = lo
            for j in range(lo, hi):                # Lomuto partition: smaller items to the left
                if a[j] < pivot:
                    a[i], a[j] = a[j], a[i]
                    i += 1
            a[i], a[hi] = a[hi], a[i]              # pivot lands in its final position i
            if i - lo < hi - i:                    # keep working on the smaller side,
                stack.append((i + 1, hi))          # save the larger side for later
                hi = i - 1
            else:
                stack.append((lo, i - 1))
                lo = i + 1


def timsort(a):
    """Python's built-in sort (Timsort, written in C).

    O(n) on input that is already sorted or reversed, O(n log n) worst case,
    stable. list.sort() is the in-place twin of sorted(): same algorithm.
    """
    a.sort()


SORTING_ALGORITHMS = {
    "HeapSort": heapsort,
    "QuickSort": quicksort,
    "Timsort": timsort,
}
