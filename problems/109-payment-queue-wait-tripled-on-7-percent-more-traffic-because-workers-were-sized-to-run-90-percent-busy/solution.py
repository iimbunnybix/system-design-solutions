"""Size a worker pool from a queueing model, not from a CPU-utilisation target.

The payment-authorisation tier was sized so that workers would be 90% busy at
the forecast peak ("10% headroom"). Queueing delay does not grow linearly with
utilisation: it grows roughly like 1 / (1 - utilisation), so at 90-95% busy a
small rise in traffic multiplies the time requests spend waiting for a free
worker. This module computes the wait with the Erlang C formula (an M/M/c
queue) and picks the smallest pool that keeps the p99 wait under a target.
A seeded simulation checks that the formula matches what a real queue does.
"""
from __future__ import annotations

import heapq
import math
import random

UTILISATION_TARGET = 0.90          # the original plan: keep workers 90% busy
MEAN_SERVICE_SECONDS = 0.020       # one authorisation takes 20 ms on average
FORECAST_PEAK_PER_SECOND = 2_000   # what the capacity plan was built for
ACTUAL_PEAK_PER_SECOND = 2_150     # what arrived on the sale day (+7.5%)
WAIT_P99_TARGET_SECONDS = 0.010    # at most 10 ms queueing for 99% of requests
PERCENTILE = 0.99


def naive_workers_for_utilisation(arrival_rate: float, mean_service_seconds: float,
                                  utilisation_target: float = UTILISATION_TARGET) -> int:
    """Original plan: enough workers that they are `utilisation_target` busy."""
    busy_workers_needed = arrival_rate * mean_service_seconds
    return math.ceil(busy_workers_needed / utilisation_target)


def offered_load(arrival_rate: float, mean_service_seconds: float) -> float:
    """Average number of workers busy at once (in 'erlangs')."""
    return arrival_rate * mean_service_seconds


def probability_of_waiting(workers: int, load: float) -> float:
    """Erlang C: chance that an arriving request finds every worker busy.

    Computed through the Erlang B recurrence, which avoids the huge
    factorials of the textbook formula and stays accurate for big pools.
    """
    if load >= workers:
        return 1.0  # the queue grows without limit; every request waits
    blocking = 1.0
    for pool_size in range(1, workers + 1):
        blocking = load * blocking / (pool_size + load * blocking)
    return workers * blocking / (workers - load * (1 - blocking))


def wait_percentile_seconds(workers: int, arrival_rate: float, mean_service_seconds: float,
                            percentile: float = PERCENTILE) -> float:
    """Queueing wait that `percentile` of requests stay under (M/M/c model).

    In an M/M/c queue the wait is 0 with probability 1 - P(wait), otherwise
    exponential with rate (workers * service_rate - arrival_rate).
    """
    load = offered_load(arrival_rate, mean_service_seconds)
    if load >= workers:
        return math.inf
    chance_to_wait = probability_of_waiting(workers, load)
    allowed_tail = 1 - percentile
    if chance_to_wait <= allowed_tail:
        return 0.0
    drain_rate = workers / mean_service_seconds - arrival_rate
    return math.log(chance_to_wait / allowed_tail) / drain_rate


def workers_for_wait_target(arrival_rate: float, mean_service_seconds: float,
                            wait_target_seconds: float = WAIT_P99_TARGET_SECONDS,
                            percentile: float = PERCENTILE) -> int:
    """Fix: the smallest pool whose p99 queueing wait meets the target."""
    if arrival_rate <= 0:
        return 1
    # Start at the bare minimum that keeps the queue from growing forever.
    workers = math.floor(offered_load(arrival_rate, mean_service_seconds)) + 1
    while wait_percentile_seconds(workers, arrival_rate, mean_service_seconds,
                                  percentile) > wait_target_seconds:
        workers += 1
    return workers


def simulate_waits(workers: int, arrival_rate: float, mean_service_seconds: float,
                   request_count: int, seed: int) -> list[float]:
    """Seeded FIFO queue simulation; returns each request's wait in seconds."""
    rng = random.Random(seed)
    # Min-heap of the times at which each worker next becomes free.
    worker_free_at = [0.0] * workers
    clock = 0.0
    waits = []
    for _ in range(request_count):
        clock += rng.expovariate(arrival_rate)
        earliest_free = heapq.heappop(worker_free_at)
        start = max(clock, earliest_free)
        waits.append(start - clock)
        heapq.heappush(worker_free_at, start + rng.expovariate(1 / mean_service_seconds))
    return waits


def percentile_of(values: list[float], percentile: float = PERCENTILE) -> float:
    """Nearest-rank percentile of a list of numbers."""
    ordered = sorted(values)
    rank = max(1, math.ceil(percentile * len(ordered)))
    return ordered[rank - 1]
