"""Partition-key choice for checkout events when some events have no user id.

Checkout events were partitioned by user id so each user's events stay in order.
Guest checkouts have no user id, so the producer sent an empty key, and every
guest event hashed to the same partition. During a sale that one partition got
most of the traffic and its consumer fell hours behind while the others idled.
This code falls back to the order id (which still keeps each order's events in
order), spreads keyless events round-robin, and flags any single key that
carries an outsized share of traffic so the next "default key" is caught early.
"""
from __future__ import annotations

import zlib
from collections import Counter
from dataclasses import dataclass
from typing import Iterable

PARTITION_COUNT = 12

# One key should never carry more than this share of a window's events; a real
# customer cannot place a fifth of all orders, so a key above it is a bug.
HOT_KEY_SHARE_THRESHOLD = 0.20

# Ignore tiny windows: with 3 events, one key is trivially 33%.
MIN_EVENTS_FOR_HOT_KEY_CHECK = 100


@dataclass(frozen=True)
class CheckoutEvent:
    """One event in a checkout (cart created, paid, ...)."""

    order_id: str | None
    user_id: str | None


def stable_partition(key: str, partition_count: int = PARTITION_COUNT) -> int:
    """Map a key to a partition with a hash that is identical on every process.

    Python's built-in hash() of a str is salted per process, so it cannot be
    used to route keys consistently across producers.
    """
    return zlib.crc32(key.encode("utf-8")) % partition_count


def naive_partition_for(event: CheckoutEvent) -> int:
    """Original producer: key = user id, or "" for guests.

    Every guest event gets the same key, so all of them land on one partition.
    """
    key = event.user_id or ""
    return stable_partition(key)


def partition_key_for(event: CheckoutEvent) -> str | None:
    """Pick the key whose ordering we actually need, or None if there is none.

    Ordering only matters within one order (created -> paid -> shipped), and
    a user's events keep that because they all share the user id. Guests have
    no user id, but their order id gives the same per-order guarantee.
    """
    if event.user_id:
        return f"user:{event.user_id}"
    if event.order_id:
        return f"order:{event.order_id}"
    return None


class Partitioner:
    """Routes events by key, spreading keyless events round-robin."""

    def __init__(self, partition_count: int = PARTITION_COUNT) -> None:
        self.partition_count = partition_count
        self._next_keyless_partition = 0

    def partition_for(self, event: CheckoutEvent) -> int:
        """Return the partition for one event."""
        key = partition_key_for(event)
        if key is not None:
            return stable_partition(key, self.partition_count)
        # No ordering requirement at all, so any partition is fine; rotating
        # keeps keyless events from piling up anywhere.
        partition = self._next_keyless_partition
        self._next_keyless_partition = (partition + 1) % self.partition_count
        return partition


def find_hot_keys(keys: Iterable[str | None],
                  threshold: float = HOT_KEY_SHARE_THRESHOLD) -> dict[str, float]:
    """Return keys whose share of the window exceeds the threshold.

    This is the alarm that would have caught the original bug in minutes:
    the empty key carried well over half of all events.
    """
    counts = Counter(key if key is not None else "<none>" for key in keys)
    total = sum(counts.values())
    if total < MIN_EVENTS_FOR_HOT_KEY_CHECK:
        return {}
    hot: dict[str, float] = {}
    for key, count in counts.items():
        share = count / total
        if share > threshold:
            hot[key] = share
    return hot


def events_per_partition(partitions: Iterable[int],
                         partition_count: int = PARTITION_COUNT) -> list[int]:
    """Count how many events each partition received."""
    counts = [0] * partition_count
    for partition in partitions:
        counts[partition] += 1
    return counts


def hottest_partition_share(counts: list[int]) -> float:
    """Fraction of all events that went to the busiest partition."""
    total = sum(counts)
    if total == 0:
        return 0.0
    return max(counts) / total


def drain_seconds(counts: list[int], events_per_second_per_consumer: float) -> float:
    """Time until every partition is processed, with one consumer per partition.

    The job is only as fast as its busiest partition, because a partition is
    consumed by exactly one consumer.
    """
    return max(counts) / events_per_second_per_consumer
