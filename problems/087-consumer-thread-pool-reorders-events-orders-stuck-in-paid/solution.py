"""Parallel processing inside one partition without breaking per-key order.

The order-status service reads one log partition, where every event for an
order is in order (created, paid, shipped). To go faster it handed each
message to the next free thread of an 8-thread pool. "paid" handlers call a
slow fraud API while "shipped" handlers are quick, so a "shipped" event often
finished before the "paid" event of the same order, and the later-finishing
"paid" overwrote it: orders that had left the warehouse showed "paid".

The fix keeps the parallelism but routes every message for the same key to
the same lane (a stable hash of the key), and each lane processes its
messages one at a time in log order. Different orders still run in parallel.

Threads are simulated with a deterministic event clock so the tests are
repeatable; the scheduling logic is the same as with real threads.
"""
from __future__ import annotations

import zlib
from dataclasses import dataclass

WORKER_COUNT = 8


@dataclass(frozen=True)
class Message:
    offset: int
    order_id: str
    status: str
    arrival_ms: float
    processing_ms: float


@dataclass(frozen=True)
class Completion:
    message: Message
    finished_ms: float


def naive_pool_schedule(messages: list[Message], workers: int = WORKER_COUNT) -> list[Completion]:
    """Original consumer: each message goes to whichever thread is free first."""
    free_at = [0.0] * workers
    completions = []
    for message in messages:
        worker = free_at.index(min(free_at))
        start = max(message.arrival_ms, free_at[worker])
        finished = start + message.processing_ms
        free_at[worker] = finished
        completions.append(Completion(message, finished))
    return completions


def lane_for(key: str, lanes: int) -> int:
    """Stable lane for a key. Python's hash() is salted per process, crc32 is not."""
    return zlib.crc32(key.encode("utf-8")) % lanes


def keyed_lane_schedule(messages: list[Message], lanes: int = WORKER_COUNT) -> list[Completion]:
    """Fixed consumer: one sequential lane per key hash, lanes run in parallel."""
    free_at = [0.0] * lanes
    completions = []
    for message in messages:
        # Same order -> same lane -> runs after its predecessor finishes.
        lane = lane_for(message.order_id, lanes)
        start = max(message.arrival_ms, free_at[lane])
        finished = start + message.processing_ms
        free_at[lane] = finished
        completions.append(Completion(message, finished))
    return completions


def apply_in_completion_order(completions: list[Completion]) -> dict[str, str]:
    """The database sees writes when handlers finish; the last write wins."""
    # Ties are broken by offset, as a real database would see one of them first.
    ordered = sorted(completions, key=lambda item: (item.finished_ms, item.message.offset))
    status_by_order: dict[str, str] = {}
    for completion in ordered:
        status_by_order[completion.message.order_id] = completion.message.status
    return status_by_order


def expected_final_status(messages: list[Message]) -> dict[str, str]:
    """Correct result: the status of each order's last event in log order."""
    status_by_order: dict[str, str] = {}
    for message in sorted(messages, key=lambda item: item.offset):
        status_by_order[message.order_id] = message.status
    return status_by_order


def wrong_orders(messages: list[Message], completions: list[Completion]) -> list[str]:
    """Orders whose stored status is not the status of their latest event."""
    expected = expected_final_status(messages)
    actual = apply_in_completion_order(completions)
    wrong = []
    for order_id, status in expected.items():
        if actual.get(order_id) != status:
            wrong.append(order_id)
    return wrong


def per_key_order_preserved(completions: list[Completion]) -> bool:
    """True if, for every key, events finish in the same order as their offsets."""
    last_finish_by_key: dict[str, tuple[float, int]] = {}
    for completion in sorted(completions, key=lambda item: item.message.offset):
        key = completion.message.order_id
        previous = last_finish_by_key.get(key)
        if previous is not None and completion.finished_ms <= previous[0]:
            return False
        last_finish_by_key[key] = (completion.finished_ms, completion.message.offset)
    return True


def makespan_ms(completions: list[Completion]) -> float:
    """Time until the last message is processed (throughput proxy)."""
    return max((completion.finished_ms for completion in completions), default=0.0)
