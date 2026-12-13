"""Fixed-window rate limiting let twice the limit through around each window boundary.

All notification workers share a per-provider limit of 1,000 SMS per minute,
enforced with a counter keyed by the current clock minute in a shared store.
The SMS provider enforces the same limit over ANY rolling 60 seconds. A queue
backlog sent 1,000 messages in the last second of one minute and 1,000 more in
the first second of the next: both windows were within quota, the provider saw
2,000 in two seconds, and suspended the account. The fix counts short
sub-windows and sums the most recent ones so that every rolling minute is
covered, which a shared store can still do with a few counters per key.
"""
from __future__ import annotations

import random

LIMIT_PER_WINDOW = 1_000
WINDOW_SECONDS = 60
SUB_WINDOW_SECONDS = 10


class FixedWindowLimiter:
    """Original limiter: one counter per (key, clock minute), like INCR key:minute in Redis."""

    def __init__(self, limit: int = LIMIT_PER_WINDOW, window_seconds: int = WINDOW_SECONDS):
        self.limit = limit
        self.window_seconds = window_seconds
        self.counters: dict[tuple[str, int], int] = {}

    def allow(self, key: str, now: float) -> bool:
        """Admit if this clock window has room."""
        # Bug: the counter resets at the boundary, so a burst just before and
        # just after it are judged by two different counters.
        window = int(now // self.window_seconds)
        count = self.counters.get((key, window), 0)
        if count >= self.limit:
            return False
        self.counters[(key, window)] = count + 1
        return True


class SubWindowLimiter:
    """Fixed limiter: sum counters for the current sub-window and every one that a
    rolling window ending now could overlap.

    With 10 s sub-windows that is the current one plus the previous 6, which
    always contain the last 60 s, so no rolling minute can exceed the limit.
    """

    def __init__(self, limit: int = LIMIT_PER_WINDOW, window_seconds: int = WINDOW_SECONDS,
                 sub_window_seconds: int = SUB_WINDOW_SECONDS):
        if window_seconds % sub_window_seconds != 0:
            raise ValueError("window must be a whole number of sub-windows")
        self.limit = limit
        self.sub_window_seconds = sub_window_seconds
        self.sub_windows_per_window = window_seconds // sub_window_seconds
        self.counters: dict[tuple[str, int], int] = {}

    def recent_count(self, key: str, current: int) -> int:
        """Requests admitted in the current sub-window and the previous full window's worth."""
        total = 0
        for sub_window in range(current - self.sub_windows_per_window, current + 1):
            total += self.counters.get((key, sub_window), 0)
        return total

    def allow(self, key: str, now: float) -> bool:
        """Admit only if the last 60-70 s of admitted requests leave room."""
        current = int(now // self.sub_window_seconds)
        if self.recent_count(key, current) >= self.limit:
            return False
        self.counters[(key, current)] = self.counters.get((key, current), 0) + 1
        return True


def max_in_any_rolling_window(timestamps: list[float], window_seconds: float = WINDOW_SECONDS) -> int:
    """The most requests that fall in any window (t - window, t], as the provider counts."""
    ordered = sorted(timestamps)
    best = 0
    start = 0
    for end in range(len(ordered)):
        # Slide the left edge until everything is within one window of `end`.
        while ordered[end] - ordered[start] >= window_seconds:
            start += 1
        best = max(best, end - start + 1)
    return best


def send_burst(limiter, times: list[float]) -> list[float]:
    """Try to send at each time; return the times that were admitted."""
    admitted = []
    for when in times:
        if limiter.allow("sms-provider", when):
            admitted.append(when)
    return admitted


def boundary_burst() -> list[float]:
    """A backlog drains: 1,500 attempts in second 59 and 1,500 in second 60."""
    times = []
    for index in range(1_500):
        times.append(59.0 + index / 1_500)
    for index in range(1_500):
        times.append(60.0 + index / 1_500)
    return times


def bursty_day(seed: int, minutes: int = 600) -> list[float]:
    """Queue backlogs drain in random bursts of up to 1,500 attempts lasting a few seconds."""
    rng = random.Random(seed)
    times = []
    for minute in range(minutes):
        if rng.random() < 0.3:
            start = minute * 60 + rng.uniform(0, 60)
            burst_size = rng.randint(200, 1_500)
            for index in range(burst_size):
                times.append(start + index * 0.002)
    times.sort()
    return times
