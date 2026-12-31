"""Count write-quorum acknowledgements per distinct replica, not per message.

A key-value store replicates each write to 3 replicas and reports success
after 2 acknowledgements (N=3, W=2). The coordinator resends the write to
replicas that have not answered after RETRY_INTERVAL. When one replica was
slow and the other two were cut off, the slow replica received the original
and the retry and acknowledged both. The coordinator added 1 per ack, reached
2 and told the client "saved" while only one machine had the data. When that
machine died the acknowledged write was gone.

The fix keeps the SET of replica names that acknowledged this write (acks
carry the write id, so a late ack from an earlier write is ignored) and
succeeds only when the set has W members.
"""
from __future__ import annotations

from dataclasses import dataclass

REPLICAS = ("r1", "r2", "r3")
WRITE_QUORUM = 2
RETRY_INTERVAL_MS = 100
WRITE_DEADLINE_MS = 500


@dataclass(frozen=True)
class Ack:
    arrives_at_ms: int
    replica: str
    write_id: str


@dataclass
class WriteResult:
    success: bool
    decided_at_ms: int
    acked_by: frozenset[str]


def send_times_ms() -> list[int]:
    """The coordinator sends at 0 ms and resends every RETRY_INTERVAL_MS until the deadline."""
    return list(range(0, WRITE_DEADLINE_MS, RETRY_INTERVAL_MS))


def simulate_acks(write_id: str, latencies_ms: dict[str, int | None]) -> list[Ack]:
    """Every send to a reachable replica produces an ack after that replica's latency.

    latencies_ms maps a replica to its round-trip time, or None if it is
    unreachable. To keep the model small every attempt is resent to every
    replica; a replica that receives a write twice stores it once and acks
    twice, which is what idempotent replicas do.
    """
    acks = []
    for sent_at in send_times_ms():
        for replica in REPLICAS:
            latency = latencies_ms.get(replica)
            if latency is not None:
                acks.append(Ack(sent_at + latency, replica, write_id))
    acks.sort(key=lambda ack: ack.arrives_at_ms)
    return acks


def naive_wait_for_quorum(write_id: str, acks: list[Ack]) -> WriteResult:
    """Original coordinator: one more ack means one more copy."""
    ack_count = 0
    acked_by: set[str] = set()
    for ack in acks:
        if ack.arrives_at_ms > WRITE_DEADLINE_MS:
            break
        # Bug: a duplicate ack from the same replica is counted again.
        ack_count += 1
        acked_by.add(ack.replica)
        if ack_count >= WRITE_QUORUM:
            return WriteResult(True, ack.arrives_at_ms, frozenset(acked_by))
    return WriteResult(False, WRITE_DEADLINE_MS, frozenset(acked_by))


def wait_for_quorum(write_id: str, acks: list[Ack]) -> WriteResult:
    """Fixed coordinator: success only when W different replicas confirmed THIS write."""
    acked_by: set[str] = set()
    for ack in acks:
        if ack.arrives_at_ms > WRITE_DEADLINE_MS:
            break
        # A late ack for an earlier write says nothing about this one.
        if ack.write_id != write_id or ack.replica not in REPLICAS:
            continue
        acked_by.add(ack.replica)
        if len(acked_by) >= WRITE_QUORUM:
            return WriteResult(True, ack.arrives_at_ms, frozenset(acked_by))
    return WriteResult(False, WRITE_DEADLINE_MS, frozenset(acked_by))


def copies_left_after_failure(result: WriteResult, failed_replica: str) -> int:
    """How many replicas still hold the write after one machine is lost."""
    return len(result.acked_by - {failed_replica})
