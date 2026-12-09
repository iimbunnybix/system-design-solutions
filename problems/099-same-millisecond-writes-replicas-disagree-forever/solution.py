"""Last-write-wins replicas that never converge on same-millisecond writes.

A replicated key-value store resolves conflicts with last-write-wins (LWW):
each write carries the millisecond it was made, and a replica replaces its
value only if an incoming write is strictly newer. When two replicas accept
writes to the same key in the same millisecond, neither write is "newer", so
each replica keeps whichever it saw first. Delivery order differs per
replica, so they keep different values forever and anti-entropy never fixes it.

The fix gives every write a version that is unique and totally ordered:
(timestamp, node id, per-node sequence). Ties on time are broken the same
way on every replica, so all replicas pick the same winner whatever order
the writes arrive in.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class Write:
    """One client write, as stamped by the node that accepted it."""

    key: str
    value: str
    timestamp_ms: int
    node_id: str
    # Counts writes on one node, so two writes on the same node in the same
    # millisecond still have different versions.
    sequence: int


# Decides whether an incoming write should replace the stored one.
IsNewer = Callable[["Write", "Write"], bool]


def naive_is_newer(incoming: Write, current: Write) -> bool:
    """Original rule: replace only when the timestamp is strictly larger.

    On a tie this keeps whatever the replica already has, i.e. the write it
    happened to receive first.
    """
    return incoming.timestamp_ms > current.timestamp_ms


def version(write: Write) -> tuple[int, str, int]:
    """A total order over writes: time first, then node id, then sequence."""
    return (write.timestamp_ms, write.node_id, write.sequence)


def fixed_is_newer(incoming: Write, current: Write) -> bool:
    """Fixed rule: compare full versions, so ties break identically everywhere."""
    return version(incoming) > version(current)


class Replica:
    """One copy of the store; ``is_newer`` decides which write wins."""

    def __init__(self, node_id: str, is_newer: IsNewer = naive_is_newer) -> None:
        self.node_id = node_id
        self.is_newer = is_newer
        self.data: dict[str, Write] = {}
        self.next_sequence = 0

    def write_locally(self, key: str, value: str, timestamp_ms: int) -> Write:
        """Accept a client write and return it so it can be replicated."""
        self.next_sequence += 1
        write = Write(key, value, timestamp_ms, self.node_id, self.next_sequence)
        self.apply(write)
        return write

    def apply(self, write: Write) -> None:
        """Merge a write from a client, replication or anti-entropy."""
        current = self.data.get(write.key)
        if current is None or self.is_newer(write, current):
            self.data[write.key] = write

    def value_of(self, key: str) -> str | None:
        """The value a client reading this replica would see."""
        write = self.data.get(key)
        return None if write is None else write.value


def anti_entropy(replicas: list[Replica]) -> None:
    """Every replica sends every stored write to every other replica."""
    for sender in replicas:
        for write in list(sender.data.values()):
            for receiver in replicas:
                if receiver is not sender:
                    receiver.apply(write)


def diverged_keys(replicas: list[Replica]) -> list[str]:
    """Keys whose value is not the same on every replica."""
    all_keys = set()
    for replica in replicas:
        all_keys.update(replica.data)
    diverged = []
    for key in sorted(all_keys):
        values = {replica.value_of(key) for replica in replicas}
        if len(values) > 1:
            diverged.append(key)
    return diverged


def simulate(is_newer: IsNewer, key_count: int, window_ms: int, seed: int) -> list[str]:
    """Two random replicas of three write each key at a random ms in a window.

    Each write is then replicated to the others in a random order, followed by
    a full anti-entropy pass. Returns the keys that still disagree.
    """
    rng = random.Random(seed)
    replicas = [Replica(name, is_newer) for name in ("eu", "us", "ap")]
    pending: list[Write] = []
    for index in range(key_count):
        key = f"user:{index}"
        writers = rng.sample(replicas, 2)
        for writer in writers:
            timestamp = rng.randrange(window_ms)
            pending.append(writer.write_locally(key, f"from-{writer.node_id}", timestamp))
    # Replication delivers writes in a different order to each replica.
    for receiver in replicas:
        deliveries = list(pending)
        rng.shuffle(deliveries)
        for write in deliveries:
            receiver.apply(write)
    anti_entropy(replicas)
    return diverged_keys(replicas)
