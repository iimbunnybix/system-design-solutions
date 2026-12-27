"""Keep per-partition order when a producer retries with several batches in flight.

The pricing service publishes price changes to a partitioned log, keyed by
product, with several batches in flight at once for throughput. One batch
timed out on the network and was retried; meanwhile the batch sent after it
had already been written. The retry was appended last, so consumers applied
the older prices after the newer ones and products showed yesterday's price.

The fix is the idempotent-producer protocol: the producer numbers its batches
per partition, and the broker appends a batch only if it carries the next
expected number. A later batch that arrives early is rejected and resent in
order; a retry of a batch already written is acknowledged as a duplicate
without being written twice.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Ack(Enum):
    APPENDED = "appended"
    DUPLICATE = "duplicate"          # already in the log: success, nothing written
    OUT_OF_ORDER = "out_of_order"    # an earlier batch is missing: resend later
    LOST = "lost"                    # request or reply lost on the network


@dataclass(frozen=True)
class Batch:
    sequence: int
    updates: tuple[tuple[str, int], ...]   # (product_id, price_in_cents)


@dataclass
class FakeNetwork:
    """Scripted failures, keyed by (batch sequence, attempt number)."""
    lost_requests: set[tuple[int, int]] = field(default_factory=set)
    lost_replies: set[tuple[int, int]] = field(default_factory=set)


@dataclass
class NaiveBroker:
    """Original broker behaviour: append whatever arrives."""
    log: list[Batch] = field(default_factory=list)

    def receive(self, batch: Batch) -> Ack:
        self.log.append(batch)
        return Ack.APPENDED


@dataclass
class SequencedBroker:
    """Appends a producer's batches strictly in sequence order."""
    log: list[Batch] = field(default_factory=list)
    next_expected_sequence: int = 0

    def receive(self, batch: Batch) -> Ack:
        if batch.sequence < self.next_expected_sequence:
            # A retry of a batch we already wrote (its reply was lost).
            return Ack.DUPLICATE
        if batch.sequence > self.next_expected_sequence:
            # Writing it now would put it ahead of an earlier, missing batch.
            return Ack.OUT_OF_ORDER
        self.log.append(batch)
        self.next_expected_sequence += 1
        return Ack.APPENDED


def deliver(broker: NaiveBroker | SequencedBroker, network: FakeNetwork,
            batch: Batch, attempt: int) -> Ack:
    """One send attempt through the network."""
    if (batch.sequence, attempt) in network.lost_requests:
        return Ack.LOST
    ack = broker.receive(batch)
    if (batch.sequence, attempt) in network.lost_replies:
        # The broker did the work, but the producer never hears about it.
        return Ack.LOST
    return ack


def publish(batches: list[Batch], broker: NaiveBroker | SequencedBroker,
            network: FakeNetwork, max_rounds: int = 10) -> None:
    """Send all batches in flight together; resend any not acknowledged, in order.

    Each round sends every unacknowledged batch, oldest first, like a producer
    with several requests in flight that retries failed ones.
    """
    attempts = {batch.sequence: 0 for batch in batches}
    unacknowledged = list(batches)
    for _ in range(max_rounds):
        if not unacknowledged:
            return
        still_waiting = []
        for batch in unacknowledged:
            attempts[batch.sequence] += 1
            ack = deliver(broker, network, batch, attempts[batch.sequence])
            if ack in (Ack.LOST, Ack.OUT_OF_ORDER):
                still_waiting.append(batch)
        unacknowledged = still_waiting
    raise TimeoutError(f"{len(unacknowledged)} batches never acknowledged")


def current_prices(log: list[Batch]) -> dict[str, int]:
    """What a consumer ends up with: later log entries overwrite earlier ones."""
    prices: dict[str, int] = {}
    for batch in log:
        for product_id, price in batch.updates:
            prices[product_id] = price
    return prices
