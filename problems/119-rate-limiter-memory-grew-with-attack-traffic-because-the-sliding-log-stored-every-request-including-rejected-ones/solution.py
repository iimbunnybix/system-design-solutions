"""Rate-limit with constant memory per client instead of a log of every request.

The shared rate limiter kept, per API key, a sorted log of request timestamps
for the last hour (a Redis sorted set: ZADD, trim, ZCARD). Every attempt was
added before counting, rejected ones included, so a client flooding at 20
requests per second held 72,000 entries on its own, and memory grew with
attack traffic instead of with the limit. This module keeps that sliding log
for comparison and replaces it with a sliding window counter: two counters
per key, weighted by how far into the current window we are.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

WINDOW_SECONDS = 3_600
REQUESTS_PER_WINDOW = 1_000


class NaiveSlidingLogLimiter:
    """Original: one stored timestamp per attempt in the last window."""

    def __init__(self, limit: int = REQUESTS_PER_WINDOW, window: int = WINDOW_SECONDS) -> None:
        self.limit = limit
        self.window = window
        self.logs: dict[str, deque[float]] = {}

    def allow(self, key: str, now: float) -> bool:
        log = self.logs.setdefault(key, deque())
        while log and log[0] <= now - self.window:
            log.popleft()
        # The bug: the attempt is recorded before the decision, so rejected
        # requests also take memory and keep the client counted as busy.
        log.append(now)
        return len(log) <= self.limit

    def stored_entries(self) -> int:
        return sum(len(log) for log in self.logs.values())


@dataclass
class WindowCounts:
    window_index: int
    current: int = 0
    previous: int = 0


class SlidingWindowCounterLimiter:
    """Fixed: per key, the counts of the current and previous fixed window.

    The previous window's count is weighted by how much of it still overlaps
    the sliding window ending now. That assumes its requests were spread
    evenly, which makes the estimate approximate but needs only O(1) memory.
    """

    def __init__(self, limit: int = REQUESTS_PER_WINDOW, window: int = WINDOW_SECONDS) -> None:
        self.limit = limit
        self.window = window
        self.counts: dict[str, WindowCounts] = {}

    def _counts_for(self, key: str, now: float) -> WindowCounts:
        """Roll the key's counters forward to the window containing `now`."""
        window_index = int(now // self.window)
        counts = self.counts.get(key)
        if counts is None:
            counts = WindowCounts(window_index)
            self.counts[key] = counts
        elif window_index == counts.window_index + 1:
            counts.previous, counts.current = counts.current, 0
            counts.window_index = window_index
        elif window_index > counts.window_index + 1:
            # A gap of a whole window or more: nothing recent to remember.
            counts.previous, counts.current = 0, 0
            counts.window_index = window_index
        return counts

    def estimated_count(self, counts: WindowCounts, now: float) -> float:
        """Requests in the last `window` seconds, assuming the previous window was even."""
        elapsed_fraction = (now % self.window) / self.window
        return counts.previous * (1 - elapsed_fraction) + counts.current

    def allow(self, key: str, now: float) -> bool:
        counts = self._counts_for(key, now)
        if self.estimated_count(counts, now) >= self.limit:
            # Rejected requests are not counted, so a flood does not extend the block.
            return False
        counts.current += 1
        return True

    def stored_entries(self) -> int:
        """Two counters per key, whatever the traffic."""
        return 2 * len(self.counts)


def steady_traffic(rate_per_second: float, duration_seconds: int, start: float = 0.0) -> list[float]:
    """Evenly spaced request times."""
    interval = 1.0 / rate_per_second
    count = int(duration_seconds * rate_per_second)
    return [start + index * interval for index in range(count)]


def count_allowed(limiter: object, key: str, times: list[float]) -> int:
    """Send requests at `times` for one key and count how many were allowed."""
    allowed = 0
    for now in times:
        if limiter.allow(key, now):
            allowed += 1
    return allowed
