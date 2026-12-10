"""Keep per-key event order when a topic's partition count is increased.

Order events are partitioned by order id (hash of key mod partition count),
which keeps each order's events in one partition and therefore in order.
When the topic grew from 4 to 8 partitions during a sale, the same order id
started mapping to a different partition. An order's "created" event was
still waiting in its old, backlogged partition while its "cancelled" event
went to a new, empty partition and was processed first. The cancel was
ignored as unknown, then "created" arrived and the order shipped. The fix
tags records with the partitioning generation and does not process records
of a new generation until every older record has been processed.
"""
from __future__ import annotations

import zlib
from dataclasses import dataclass

CREATED = "created"
CANCELLED = "cancelled"


@dataclass(frozen=True)
class Record:
    key: str
    event: str
    generation: int


def partition_for(key: str, partition_count: int) -> int:
    """Stable hash partitioning, as Kafka's default partitioner does for keys."""
    return zlib.crc32(key.encode()) % partition_count


class Topic:
    """Partitions as FIFO lists, with a generation bumped on every resize."""

    def __init__(self, partition_count: int) -> None:
        self.partitions: list[list[Record]] = [[] for _ in range(partition_count)]
        self.generation = 1

    def append(self, key: str, event: str) -> None:
        partition = partition_for(key, len(self.partitions))
        self.partitions[partition].append(Record(key, event, self.generation))

    def resize(self, new_partition_count: int) -> None:
        """Add partitions. Existing records stay where they are."""
        while len(self.partitions) < new_partition_count:
            self.partitions.append([])
        self.generation += 1


def naive_consume(topic: Topic) -> list[Record]:
    """Consumers take one record per partition per round, all in parallel.

    A new, empty partition is consumed at once, while old partitions are
    still working through their backlog.
    """
    positions = [0] * len(topic.partitions)
    processed: list[Record] = []
    progress = True
    while progress:
        progress = False
        for partition, records in enumerate(topic.partitions):
            if positions[partition] < len(records):
                processed.append(records[positions[partition]])
                positions[partition] += 1
                progress = True
    return processed


def oldest_unprocessed_generation(topic: Topic, positions: list[int]) -> int | None:
    """Lowest generation among records not yet processed, or None if all done."""
    oldest = None
    for partition, records in enumerate(topic.partitions):
        for record in records[positions[partition]:]:
            if oldest is None or record.generation < oldest:
                oldest = record.generation
    return oldest


def fenced_consume(topic: Topic) -> list[Record]:
    """Like naive_consume, but a record waits while older-generation records remain.

    Records written before the resize used the old mapping, so the old
    partitions must be drained before any key's events can continue in its
    new partition.
    """
    positions = [0] * len(topic.partitions)
    processed: list[Record] = []
    while True:
        allowed_generation = oldest_unprocessed_generation(topic, positions)
        if allowed_generation is None:
            return processed
        for partition, records in enumerate(topic.partitions):
            if positions[partition] >= len(records):
                continue
            record = records[positions[partition]]
            # Partitions holding only newer-generation records pause here.
            if record.generation == allowed_generation:
                processed.append(record)
                positions[partition] += 1


def final_order_states(processed: list[Record]) -> dict[str, str]:
    """Apply events in processing order to a simple order state machine.

    A cancel for an order that does not exist yet is dropped, which is what
    the real order service did; the later "created" then revives the order.
    """
    states: dict[str, str] = {}
    for record in processed:
        if record.event == CREATED:
            states[record.key] = CREATED
        elif record.event == CANCELLED and record.key in states:
            states[record.key] = CANCELLED
    return states
