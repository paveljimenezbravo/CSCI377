"""Adaptive Traffic Corridor with Green-Wave Coordination (CSCI 377).

Modules
-------
config         every tunable number and file path
data_pipeline  download + clean the real NYC DOT counts
monte_carlo    turn hourly counts into individual vehicles (the 1M dataset)
sorting        HeapSort, iterative QuickSort, Timsort
queues         FIFO lane, HeapSort priority lane, emergency min-heap
controllers    fixed-timing baseline and the adaptive greedy / green-wave controller
simulation     the multi-intersection corridor simulation and its metrics
trace          records a run second by second for the visualizer
benchmarks     insert / delete / search / sort timing harness
plotting       charts for the report and presentation
"""
