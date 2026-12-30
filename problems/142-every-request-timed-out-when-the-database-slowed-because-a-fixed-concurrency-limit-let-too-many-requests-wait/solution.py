"""Adapt the concurrency limit to the backend's speed instead of fixing it.

The API let at most 200 requests be in flight at once, a limit chosen when
the database answered 2,000 queries a second. When a storage problem cut the
database to 500 a second, 200 in flight meant every request waited
200 / 500 = 0.4 s (Little's law), longer than the client's 0.25 s timeout.
The server stayed busy doing work nobody waited for, and almost nothing
succeeded.

The fix adjusts the limit every second with AIMD (additive increase,
multiplicative decrease) on observed latency: halve it when latency is above
a target, grow it slowly when below. In-flight work then matches what the
backend can finish in time, and the excess is rejected at once with a 503.
"""
from __future__ import annotations

from dataclasses import dataclass, field

BASE_LATENCY_SECONDS = 0.02      # one request with no queueing
CLIENT_TIMEOUT_SECONDS = 0.25
FIXED_LIMIT = 200
TARGET_LATENCY_SECONDS = 0.10    # well under the client timeout
MIN_LIMIT, MAX_LIMIT = 5, 1_000
ADDITIVE_INCREASE = 10
MULTIPLICATIVE_DECREASE = 0.5


@dataclass(frozen=True)
class Second:
    """What one second of traffic looked like at a given in-flight limit."""
    limit: int
    latency: float
    completed: int      # requests the server finished
    succeeded: int      # finished before the client gave up
    rejected: int       # turned away at once (fast 503)


def serve_one_second(arrivals: int, capacity_per_second: int, limit: int) -> Second:
    """Steady-state model of one second, using Little's law (in-flight = rate x latency)."""
    # The most the server can finish: backend capacity, or limit / base latency.
    max_throughput = min(capacity_per_second, limit / BASE_LATENCY_SECONDS)
    if arrivals <= max_throughput:
        completed, latency = arrivals, BASE_LATENCY_SECONDS
    else:
        # Saturated: the limit is always full, so each request waits limit / throughput.
        completed = int(max_throughput)
        latency = limit / max_throughput
    succeeded = completed if latency <= CLIENT_TIMEOUT_SECONDS else 0
    return Second(limit, latency, completed, succeeded, arrivals - completed)


def next_limit_aimd(limit: int, observed_latency: float) -> int:
    """Halve the limit when too slow, add a little when fast enough."""
    if observed_latency > TARGET_LATENCY_SECONDS:
        return max(MIN_LIMIT, int(limit * MULTIPLICATIVE_DECREASE))
    return min(MAX_LIMIT, limit + ADDITIVE_INCREASE)


@dataclass
class RunReport:
    seconds: list[Second] = field(default_factory=list)

    def succeeded_between(self, start: int, end: int) -> int:
        return sum(second.succeeded for second in self.seconds[start:end])

    def completed_between(self, start: int, end: int) -> int:
        return sum(second.completed for second in self.seconds[start:end])


def run(arrivals_per_second: int, capacity_by_second: list[int], adaptive: bool) -> RunReport:
    """Replay the timeline; the adaptive limit reacts to the previous second's latency."""
    report = RunReport()
    limit = FIXED_LIMIT
    for capacity in capacity_by_second:
        second = serve_one_second(arrivals_per_second, capacity, limit)
        report.seconds.append(second)
        if adaptive:
            limit = next_limit_aimd(limit, second.latency)
    return report
