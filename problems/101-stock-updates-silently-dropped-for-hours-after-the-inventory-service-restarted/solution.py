"""Deduplicate by sequence number without dropping everything after a restart.

The order service deduplicated stock events from each inventory producer by
remembering the highest sequence number seen and dropping anything not
above it. When an inventory instance restarted, its in-memory counter began
again at 1, so every new event looked like an old duplicate and was dropped
until the counter passed the old high-water mark: hours of stock changes.
The fix adds a producer epoch, a number that grows on every restart: a new
epoch resets the sequence, an older epoch is rejected as a zombie, and only
within one epoch are sequence numbers compared.
"""
from __future__ import annotations

from dataclasses import dataclass

ACCEPTED = "accepted"
DUPLICATE = "duplicate"
STALE_EPOCH = "stale epoch"


@dataclass(frozen=True)
class Message:
    producer_id: str
    epoch: int
    sequence: int
    payload: str


class EpochRegistry:
    """Hands out a strictly increasing epoch per producer id.

    In production this is a durable counter: a database row updated with
    UPDATE ... SET epoch = epoch + 1 RETURNING epoch, ZooKeeper/etcd, or
    the Kafka transaction coordinator.
    """

    def __init__(self) -> None:
        self.epochs: dict[str, int] = {}

    def next_epoch(self, producer_id: str) -> int:
        epoch = self.epochs.get(producer_id, 0) + 1
        self.epochs[producer_id] = epoch
        return epoch


class Producer:
    """One process lifetime of a producer: sequence numbers start at 1."""

    def __init__(self, producer_id: str, epoch: int) -> None:
        self.producer_id = producer_id
        self.epoch = epoch
        self.next_sequence = 1

    def send(self, payload: str) -> Message:
        message = Message(self.producer_id, self.epoch, self.next_sequence, payload)
        self.next_sequence += 1
        return message


# --------------------------------------------------------------------------
# ORIGINAL: highest sequence per producer, epochs ignored
# --------------------------------------------------------------------------

class NaiveDedupConsumer:
    """Drops any message whose sequence is not above the highest seen."""

    def __init__(self) -> None:
        self.highest_sequence: dict[str, int] = {}
        self.applied: list[str] = []

    def receive(self, message: Message) -> str:
        highest = self.highest_sequence.get(message.producer_id, 0)
        # After a restart the producer counts from 1 again, so this is true
        # for every new message until it passes the old high-water mark.
        if message.sequence <= highest:
            return DUPLICATE
        self.highest_sequence[message.producer_id] = message.sequence
        self.applied.append(message.payload)
        return ACCEPTED


# --------------------------------------------------------------------------
# FIX: compare (epoch, sequence), fence older epochs
# --------------------------------------------------------------------------

class DedupConsumer:
    """Tracks the current epoch and highest sequence per producer."""

    def __init__(self) -> None:
        self.position: dict[str, tuple[int, int]] = {}
        self.applied: list[str] = []
        self.gaps = 0

    def receive(self, message: Message) -> str:
        epoch, highest = self.position.get(message.producer_id, (0, 0))
        if message.epoch < epoch:
            # An old instance that has not noticed it was replaced (a
            # "zombie"). Its events may contradict the new instance's.
            return STALE_EPOCH
        if message.epoch > epoch:
            # A restarted producer: its sequence starts over.
            highest = 0
        elif message.sequence <= highest:
            return DUPLICATE
        self._count_gap(message.sequence, highest)
        self.position[message.producer_id] = (message.epoch, message.sequence)
        self.applied.append(message.payload)
        return ACCEPTED

    def _count_gap(self, sequence: int, highest: int) -> None:
        """A jump in sequence means messages were lost upstream; count it for alerting."""
        if sequence > highest + 1:
            self.gaps += 1
