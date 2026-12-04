"""A change feed that stalls forever on a sequence number nobody will ever send.

The orders service stamps every change with a number from a database
sequence, and the search indexer applies changes strictly in that order using
a reorder buffer. A transaction that takes a number and then rolls back never
publishes it, so the buffer waits for that number forever: every later change
piles up in memory and nothing reaches the search index.

The fix gives each gap a deadline on an injected clock. When the missing
number has not arrived within ``gap_timeout`` seconds (or the buffer is full),
the consumer records the gap as skipped and moves on. If the number does show
up later, it goes to a late-event handler instead of being silently dropped.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

# Real commits are a few milliseconds apart; a gap still open after this
# long almost certainly belongs to a rolled-back transaction.
DEFAULT_GAP_TIMEOUT_SECONDS = 5.0
DEFAULT_MAX_BUFFERED = 10_000
SKIP_REASON_TIMEOUT = "timeout"
SKIP_REASON_BUFFER_FULL = "buffer_full"


@dataclass(frozen=True)
class ChangeEvent:
    sequence: int
    payload: str


@dataclass(frozen=True)
class SkippedGap:
    """A sequence number the consumer gave up waiting for, and why."""

    sequence: int
    reason: str
    skipped_at: float


class FakeClock:
    """Manually advanced clock so tests control time exactly."""

    def __init__(self, start: float = 0.0) -> None:
        self.now = start

    def advance(self, seconds: float) -> None:
        self.now += seconds


class NaiveReorderBuffer:
    """Original consumer: delivers strictly in order and waits forever for gaps."""

    def __init__(self, first_sequence: int = 1) -> None:
        self.next_sequence = first_sequence
        self.pending: dict[int, ChangeEvent] = {}

    def receive(self, event: ChangeEvent) -> list[ChangeEvent]:
        """Buffer an event and return everything that is now in order."""
        if event.sequence >= self.next_sequence:
            self.pending[event.sequence] = event
        delivered = []
        while self.next_sequence in self.pending:
            delivered.append(self.pending.pop(self.next_sequence))
            self.next_sequence += 1
        return delivered


@dataclass
class GapTolerantReorderBuffer:
    """Fixed consumer: in-order delivery, but no gap can block it forever."""

    clock: FakeClock
    gap_timeout: float = DEFAULT_GAP_TIMEOUT_SECONDS
    max_buffered: int = DEFAULT_MAX_BUFFERED
    next_sequence: int = 1
    pending: dict[int, ChangeEvent] = field(default_factory=dict)
    skipped: list[SkippedGap] = field(default_factory=list)
    late_events: list[ChangeEvent] = field(default_factory=list)
    duplicates_ignored: int = 0
    # When each buffered event arrived. The oldest one tells us how long the
    # missing number has been overdue: it was due before any later number.
    received_at: dict[int, float] = field(default_factory=dict)

    def receive(self, event: ChangeEvent) -> list[ChangeEvent]:
        """Accept one event and return the events now deliverable in order."""
        if event.sequence < self.next_sequence:
            self._handle_old_event(event)
            return self.poll()
        if event.sequence not in self.pending:
            self.received_at[event.sequence] = self.clock.now
        self.pending[event.sequence] = event
        return self.poll()

    def poll(self) -> list[ChangeEvent]:
        """Deliver what is in order, skipping gaps that are past their deadline.

        Call this on a timer too, so a gap is skipped even if no new event
        arrives to trigger it.
        """
        delivered = self._drain_in_order()
        while self.pending and self._should_skip_gap():
            self._skip_gap()
            delivered.extend(self._drain_in_order())
        return delivered

    def _drain_in_order(self) -> list[ChangeEvent]:
        """Pop consecutive events starting at next_sequence."""
        delivered = []
        while self.next_sequence in self.pending:
            delivered.append(self.pending.pop(self.next_sequence))
            del self.received_at[self.next_sequence]
            self.next_sequence += 1
        return delivered

    def _should_skip_gap(self) -> bool:
        """A gap is skipped when it timed out or the buffer has no room left."""
        if len(self.pending) >= self.max_buffered:
            return True
        # Measure from the oldest waiting event, not from when this number
        # reached the head: otherwise each gap waits a full timeout in turn
        # and a feed with frequent rollbacks falls further behind forever.
        overdue_since = min(self.received_at.values())
        return self.clock.now - overdue_since >= self.gap_timeout

    def _skip_gap(self) -> None:
        """Give up on next_sequence and record it so a late arrival is noticed."""
        if len(self.pending) >= self.max_buffered:
            reason = SKIP_REASON_BUFFER_FULL
        else:
            reason = SKIP_REASON_TIMEOUT
        self.skipped.append(SkippedGap(self.next_sequence, reason, self.clock.now))
        self.next_sequence += 1

    def _handle_old_event(self, event: ChangeEvent) -> None:
        """An event behind next_sequence is either late (we skipped it) or a duplicate."""
        skipped_numbers = {gap.sequence for gap in self.skipped}
        late_numbers = {late.sequence for late in self.late_events}
        if event.sequence in skipped_numbers and event.sequence not in late_numbers:
            # Applying it now would break ordering; hand it to a repair path.
            self.late_events.append(event)
        else:
            self.duplicates_ignored += 1


@dataclass(frozen=True)
class CommittedChange:
    """A change as it reaches the consumer: when it arrives and its event."""

    arrival_time: float
    event: ChangeEvent


def simulate_commits(transactions: int, rollback_rate: float,
                     seconds_between_commits: float, seed: int) -> list[CommittedChange]:
    """Changes from a sequence-numbered table where some transactions roll back.

    Each transaction takes the next number. Rolled-back ones never publish.
    Neighbouring transactions may commit slightly out of order, which is why
    the consumer needs a reorder buffer at all.
    """
    rng = random.Random(seed)
    changes = []
    for sequence in range(1, transactions + 1):
        if rng.random() < rollback_rate:
            continue
        # Commit time jitter of up to two commit intervals reorders neighbours.
        jitter = rng.uniform(0, 2 * seconds_between_commits)
        arrival = sequence * seconds_between_commits + jitter
        changes.append(CommittedChange(arrival, ChangeEvent(sequence, f"order-{sequence}")))
    changes.sort(key=lambda change: change.arrival_time)
    return changes


def replay(changes: list[CommittedChange], consumer, clock: FakeClock | None,
           tail_seconds: float) -> list[ChangeEvent]:
    """Feed changes to a consumer at their arrival times; return what it delivered."""
    delivered = []
    for change in changes:
        if clock is not None:
            clock.now = change.arrival_time
        delivered.extend(consumer.receive(change.event))
    if clock is not None:
        # Keep the timer running after the last change so trailing gaps expire.
        clock.advance(tail_seconds)
        delivered.extend(consumer.poll())
    return delivered
