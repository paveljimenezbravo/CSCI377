"""
Signal controllers: who gets the green light, and when.

FixedTimeController   the PDF's baseline - a 90-second plan that ignores traffic
                      (optionally offset so the plan forms a green wave)
AdaptiveController    the project's controller:
                        * greedy phase allocation by weighted queue length   (algorithm 2)
                        * green-wave offsets  delta_t = distance / target speed (algorithm 2)
                        * optional emergency preemption from a min-heap keyed by ETA
                        * priority lanes sorted with the selected algorithm (HeapSort by default)

A controller is attached to one Intersection, and the simulation calls its
update(t) once per simulated second. update() sets intersection.signal to
MAIN (avenue green), CROSS (cross-street green) or None (yellow / all-red).
"""
from collections import deque

from . import config as cfg

MAIN, CROSS = "main", "cross"


def green_wave_offsets():
    """Offsets that turn a fixed plan into a green wave: offset_k = travel time from light 0."""
    offsets, distance = [], 0.0
    for k in range(cfg.N_INTERSECTIONS):
        offsets.append(round(distance / cfg.TARGET_SPEED_MPS) % cfg.FIXED_CYCLE_S)
        if k < len(cfg.SPACING_M):
            distance += cfg.SPACING_M[k]
    return offsets


class FixedTimeController:
    """Baseline: the same cycle forever, blind to queues and to emergency vehicles."""

    uses_priority_lanes = False
    preempting = False              # a fixed plan never preempts for emergency vehicles

    def __init__(self, offset_s=0):
        self.offset = offset_s
        self.main_end = cfg.FIXED_MAIN_GREEN_S
        self.cross_start = self.main_end + cfg.CLEARANCE_S
        self.cross_end = self.cross_start + cfg.FIXED_CROSS_GREEN_S
        self.switches = 0
        self.preemptions = 0
        self.x = None

    def attach(self, intersection):
        self.x = intersection

    def update(self, t):
        pos = (t - self.offset) % cfg.FIXED_CYCLE_S
        if pos < self.main_end:
            signal = MAIN
        elif pos < self.cross_start:
            signal = None
        elif pos < self.cross_end:
            signal = CROSS
        else:
            signal = None
        if signal is None and self.x.signal is not None:
            self.switches += 1
        self.x.signal = signal


class AdaptiveController:
    """Greedy phase allocation + green-wave coordination; preemption is opt-in.

    Green wave, in plain words: when this light gives the avenue a green, it
    tells the next light "about N cars will reach you delta_t seconds from now
    (delta_t = distance / 25 mph), arriving over L seconds". The next light
    adds that platoon to the avenue's weight in its greedy decision, so it
    opens the green just as the platoon arrives - unless the cross street has
    been waiting long enough to outweigh it.
    """

    uses_priority_lanes = True

    def __init__(self, green_wave=True, preemption=False):
        self.green_wave = green_wave
        self.preemption = preemption
        self.x = None
        self.downstream = None          # the next controller up the avenue
        self.travel_s = 0.0             # delta_t = distance to it / target speed
        # Platoons announced by the upstream light, earliest first. Each is a list
        # [window start, window end, head arrival time, length s, vehicles, already forwarded]
        self.windows = deque()
        self.phase = MAIN               # approach that has, or last had, the green
        self.in_clearance = False
        self.clear_until = 0
        self.next_phase = MAIN
        self.next_duration = cfg.MIN_GREEN_S
        self.next_platoon = None
        self.green_start = 0
        self.green_until = cfg.MIN_GREEN_S
        self.preempting = False
        self.switches = 0
        self.preemptions = 0

    def attach(self, intersection):
        self.x = intersection
        intersection.signal = MAIN

    def link_downstream(self, controller, distance_m):
        self.downstream = controller
        self.travel_s = distance_m / cfg.TARGET_SPEED_MPS

    def add_window(self, head, length, vehicles):
        """Called by the upstream light: `vehicles` cars arrive from time `head` for `length` s."""
        start = head - cfg.GREEN_WAVE_LEAD_S
        end = head + length + cfg.GREEN_WAVE_TAIL_S
        if self.windows and start <= self.windows[-1][1]:           # overlaps: merge platoons
            w = self.windows[-1]
            w[3] = max(w[2] + w[3], head + length) - w[2]
            w[1] = max(w[1], end)
            w[4] += vehicles
        else:
            self.windows.append([start, end, head, length, vehicles, False])

    # ------------------------------------------------------------------ per second
    def update(self, t):
        x = self.x
        windows = self.windows
        while windows and windows[0][1] < t:
            windows.popleft()

        # Algorithm 3 - emergency preemption: only the heap root is inspected, O(1).
        if self.preemption:
            root = x.emergency.peek()
            if root is not None and root[0] - t <= cfg.PREEMPT_WINDOW_S:
                target = root[2]
                if not self.preempting:
                    self.preempting = True
                    self.preemptions += 1
                if self.in_clearance:
                    self.next_phase = target
                elif self.phase != target:
                    self._begin_clearance(t, target, cfg.MIN_GREEN_S, None)
            else:
                self.preempting = False

        # Yellow + all-red: nobody moves until it ends.
        if self.in_clearance:
            if t < self.clear_until:
                x.signal = None
                return
            self._begin_green(t)

        # Hold the green while an emergency vehicle is coming, or until its time is up
        # (ending early if its queue has emptied - "gap-out").
        if self.preempting or (t < self.green_until and not self._gap_out(t)):
            x.signal = self.phase
            return

        # Cycle boundary - algorithm 2, greedy phase allocation.
        choice, duration, platoon = self._decide(t)
        if choice == self.phase:
            self.green_until = t + duration
            if choice == MAIN:
                self._notify_downstream(t, duration, platoon)
            x.signal = self.phase
        else:
            self._begin_clearance(t, choice, duration, platoon)
            x.signal = None

    # ------------------------------------------------------------------ helpers
    def _gap_out(self, t):
        """True when the current green can end early: its queue is empty, minimum green is
        served, and no announced platoon is passing through right now."""
        if t - self.green_start < cfg.MIN_GREEN_S or self.x.longest_queue(self.phase) > 0:
            return False
        return not (self.phase == MAIN and self.windows and self.windows[0][0] <= t)

    def _decide(self, t):
        """Greedy rule: green to the approach with the larger weighted queue length.

        weight = vehicles waiting x their mean wait (= their total wait), and for the
        avenue also + platoon vehicles x the delay a red would cost them.
        Returns (approach, green seconds, platoon window that drove the choice or None).
        """
        x = self.x
        other = CROSS if self.phase == MAIN else MAIN
        if x.oldest_wait(other, t) >= cfg.MAX_WAIT_S:            # starvation guard
            return other, self._green_needed(other), None
        w_main = x.total_wait(MAIN, t)
        w_cross = x.total_wait(CROSS, t)
        platoon = None
        if self.green_wave and self.windows and self.windows[0][0] <= t + cfg.CLEARANCE_S:
            platoon = self.windows[0]                            # arriving now or within clearance
            w_main += platoon[4] * (cfg.CLEARANCE_S + cfg.MIN_GREEN_S)
        if w_main == 0 and w_cross == 0:
            return MAIN, cfg.REST_EXTENSION_S, None              # nobody waiting: rest on the avenue
        if w_main >= w_cross:
            duration = self._green_needed(MAIN)
            if platoon is not None:                              # keep green until it has passed
                duration = min(cfg.MAX_GREEN_S, max(duration, platoon[1] - t))
            return MAIN, duration, platoon
        return CROSS, self._green_needed(CROSS), None

    def _green_needed(self, approach):
        """Enough green to empty the longest lane, kept within [MIN_GREEN_S, MAX_GREEN_S]."""
        needed = self.x.longest_queue(approach) * cfg.SAT_HEADWAY_S + 2
        return min(cfg.MAX_GREEN_S, max(cfg.MIN_GREEN_S, needed))

    def _begin_clearance(self, t, target, duration, platoon):
        self.in_clearance = True
        self.clear_until = t + cfg.CLEARANCE_S
        self.next_phase = target
        self.next_duration = duration
        self.next_platoon = platoon
        self.switches += 1

    def _begin_green(self, t):
        self.in_clearance = False
        self.phase = self.next_phase
        self.green_start = t
        self.green_until = t + self.next_duration
        self.x.reorder(self.phase, t)          # Algorithm 1: sort priority lanes before discharge
        if self.phase == MAIN:
            self._notify_downstream(t, self.next_duration, self.next_platoon)

    def _notify_downstream(self, t, duration, platoon):
        """Green-wave offset: cars released here reach the next light delta_t later."""
        if not self.green_wave or self.downstream is None:
            return
        queued = sum(len(lane.queue) for lane in self.x.lanes[MAIN])
        if platoon is not None and not platoon[5]:
            # Pass the platoon on with its own length (so windows don't grow light by light),
            # plus the cars that were queued here and leave with it.
            head = max(platoon[2], t) + self.travel_s
            length = platoon[3]
            vehicles = platoon[4] + queued
            platoon[5] = True
        else:
            head, length, vehicles = t + self.travel_s, duration, queued
        if vehicles > 0:
            self.downstream.add_window(head, length, vehicles)
