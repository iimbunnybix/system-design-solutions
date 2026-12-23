"""A retry topic reordered events for the same order, so cancelled orders shipped.

Order events are partitioned by order id, so they arrive in order. When the
consumer failed to apply one (a database timeout), it moved the event to a
retry topic and carried on. The order's next event (CANCELLED) was applied
right away; minutes later the retry consumer applied the old PAID event on top
of it, and the warehouse shipped a cancelled order.

The fix keeps per-key order: once an event for an order is parked for retry,
every later event for that order is parked behind it, and parked events are
replayed strictly in order. Other orders keep flowing.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field


@dataclass(frozen=True)
class OrderEvent:
    order_id: str
    sequence: int   # position of the event within its order's history
    status: str


class TransientError(Exception):
    """A failure worth retrying later (timeout, lock wait, broker hiccup)."""


@dataclass
class FlakyOrderStore:
    """Applies status changes; fails once for each event listed in fail_once."""

    fail_once: set[tuple[str, int]] = field(default_factory=set)
    statuses: dict[str, str] = field(default_factory=dict)
    applied: list[tuple[str, int]] = field(default_factory=list)

    def apply(self, event: OrderEvent) -> None:
        attempt_key = (event.order_id, event.sequence)
        if attempt_key in self.fail_once:
            self.fail_once.discard(attempt_key)
            raise TransientError(f"timeout applying {attempt_key}")
        self.statuses[event.order_id] = event.status
        self.applied.append(attempt_key)


def naive_consume(store: FlakyOrderStore, events: list[OrderEvent]) -> None:
    """Original consumer: failures go to a retry topic that is drained afterwards."""
    retry_topic: list[OrderEvent] = []
    for event in events:
        try:
            store.apply(event)
        except TransientError:
            retry_topic.append(event)
    # The retry consumer runs later, after newer events were already applied.
    for event in retry_topic:
        store.apply(event)


@dataclass
class KeyOrderedConsumer:
    """Consumer that parks an order's events behind its first failed one."""

    store: FlakyOrderStore
    parked: dict[str, deque[OrderEvent]] = field(default_factory=dict)

    def handle(self, event: OrderEvent) -> None:
        """Apply a new event, or park it if its order already has a parked event."""
        if event.order_id in self.parked:
            # Applying it now would jump ahead of the event waiting for retry.
            self.parked[event.order_id].append(event)
            return
        try:
            self.store.apply(event)
        except TransientError:
            self.parked[event.order_id] = deque([event])

    def retry_parked(self) -> None:
        """Replay each order's parked events in order, stopping at the first failure."""
        for order_id in list(self.parked):
            queue = self.parked[order_id]
            while queue:
                try:
                    self.store.apply(queue[0])
                except TransientError:
                    break  # keep the order blocked; try again on the next round
                queue.popleft()
            if not queue:
                del self.parked[order_id]

    def blocked_orders(self) -> list[str]:
        """Orders waiting on a retry; worth a metric and an alert if it grows."""
        return sorted(self.parked)


def consume(store: FlakyOrderStore, events: list[OrderEvent], retry_rounds: int = 3) -> KeyOrderedConsumer:
    """Fixed flow: handle the stream, then run a few retry rounds."""
    consumer = KeyOrderedConsumer(store)
    for event in events:
        consumer.handle(event)
    for _ in range(retry_rounds):
        if not consumer.parked:
            break
        consumer.retry_parked()
    return consumer
