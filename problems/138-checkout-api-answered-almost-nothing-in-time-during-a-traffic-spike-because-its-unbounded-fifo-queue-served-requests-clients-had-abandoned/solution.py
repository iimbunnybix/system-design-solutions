"""Keep serving useful requests during overload instead of abandoned ones.

The checkout API queued every incoming request in an unbounded FIFO queue in
front of its workers. During a traffic spike 50% above capacity the queue grew
until the wait exceeded the clients' 1-second timeout. From then on the server
worked flat out on requests whose callers had already given up, so almost no
answer arrived in time, and the backlog kept it useless for a while after the
spike ended.

The fix bounds the queue to what can be served within the timeout (excess is
rejected at once with a fast 503 the client can retry) and drops any queued
request that can no longer finish before its caller's deadline.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

SERVICE_MS = 10                 # one worker, so capacity is 100 requests/second
CLIENT_TIMEOUT_MS = 1_000
# Requests that can still be served in time if they are at the back of the queue,
# with half the timeout left as headroom for network and client time.
MAX_QUEUE_LENGTH = (CLIENT_TIMEOUT_MS // 2) // SERVICE_MS


@dataclass
class Outcome:
    on_time: int = 0      # answered within the client's timeout: useful work
    too_late: int = 0     # answered after the client gave up: wasted work
    rejected: int = 0     # refused at once (503) or dropped before processing


def arrival_times(phases: list[tuple[int, int]]) -> list[int]:
    """Evenly spaced arrival times (ms) for phases of (requests per second, seconds)."""
    times = []
    phase_start = 0
    for rate, seconds in phases:
        for index in range(rate * seconds):
            times.append(phase_start + index * 1_000 // rate)
        phase_start += seconds * 1_000
    return times


def finish_request(arrived_at: int, finished_at: int, outcome: Outcome) -> None:
    """Count a processed request as useful or wasted."""
    if finished_at - arrived_at <= CLIENT_TIMEOUT_MS:
        outcome.on_time += 1
    else:
        outcome.too_late += 1


def naive_serve(arrivals: list[int]) -> Outcome:
    """Original server: unbounded FIFO queue, every request is processed."""
    outcome = Outcome()
    worker_free_at = 0
    for arrived_at in arrivals:
        # FIFO with one worker: each request starts when the previous one finishes.
        started_at = max(arrived_at, worker_free_at)
        worker_free_at = started_at + SERVICE_MS
        finish_request(arrived_at, worker_free_at, outcome)
    return outcome


def can_still_finish(arrived_at: int, now: int) -> bool:
    """True if starting this request now would answer before the caller's timeout."""
    return now + SERVICE_MS - arrived_at <= CLIENT_TIMEOUT_MS


def start_waiting(queue: deque[int], now: float, worker_free_at: int, outcome: Outcome) -> int:
    """Run queued requests that start before ``now``; return when the worker is free."""
    while queue and worker_free_at <= now:
        arrived_at = queue.popleft()
        start = max(arrived_at, worker_free_at)
        if not can_still_finish(arrived_at, start):
            # Its caller will have given up: skipping it frees the worker for one that can.
            outcome.rejected += 1
            continue
        worker_free_at = start + SERVICE_MS
        finish_request(arrived_at, worker_free_at, outcome)
    return worker_free_at


def bounded_serve(arrivals: list[int]) -> Outcome:
    """Bounded queue with fast rejection, and deadline checks before processing."""
    outcome = Outcome()
    queue: deque[int] = deque()
    worker_free_at = 0
    for arrived_at in arrivals:
        worker_free_at = start_waiting(queue, arrived_at, worker_free_at, outcome)
        if len(queue) >= MAX_QUEUE_LENGTH:
            outcome.rejected += 1
        else:
            queue.append(arrived_at)
    start_waiting(queue, float("inf"), worker_free_at, outcome)
    return outcome
