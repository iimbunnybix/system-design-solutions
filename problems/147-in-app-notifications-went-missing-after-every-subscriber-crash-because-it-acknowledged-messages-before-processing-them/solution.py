"""Stop losing notifications when a subscriber crashes mid-batch.

A notification subscriber pulled batches of messages from the broker,
acknowledged the whole batch at once and only then wrote each notification
into users' in-app inboxes. When the process crashed halfway through a batch,
the rest of that batch was gone: the broker had already deleted it because it
was acknowledged.

The fix acknowledges a message only after its notification is durably
written. Unacknowledged messages go back to the queue when the subscriber
disconnects, so a crash causes redelivery instead of loss. Because a crash can
also happen between the write and the ack, the inbox write is idempotent
(keyed by notification id), so a redelivered message is not shown twice.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Callable

BATCH_SIZE = 50


class SubscriberCrashed(Exception):
    """Simulates the subscriber process dying at a chosen point."""


@dataclass(frozen=True)
class Notification:
    notification_id: str
    user_id: str
    text: str


@dataclass
class Broker:
    """A queue with at-least-once delivery: unacked messages come back on disconnect."""
    queue: deque[Notification] = field(default_factory=deque)
    in_flight: dict[str, Notification] = field(default_factory=dict)
    redelivered: int = 0

    def publish(self, notification: Notification) -> None:
        """Add a message to the end of the queue."""
        self.queue.append(notification)

    def receive(self, max_count: int) -> list[Notification]:
        """Hand out up to ``max_count`` messages; they stay in flight until acked."""
        batch = []
        while self.queue and len(batch) < max_count:
            notification = self.queue.popleft()
            self.in_flight[notification.notification_id] = notification
            batch.append(notification)
        return batch

    def ack(self, notification_id: str) -> None:
        """The subscriber is done with this message; the broker deletes it for good."""
        self.in_flight.pop(notification_id, None)

    def subscriber_disconnected(self) -> None:
        """Put every unacked message back at the front of the queue, in order."""
        unacked = list(self.in_flight.values())
        self.in_flight.clear()
        self.redelivered += len(unacked)
        for notification in reversed(unacked):
            self.queue.appendleft(notification)


@dataclass
class Inbox:
    """Durable in-app notification store, one row per notification id."""
    rows: dict[str, Notification] = field(default_factory=dict)
    write_attempts: int = 0

    def write(self, notification: Notification) -> None:
        """Upsert by notification id, so writing the same message twice is harmless."""
        self.write_attempts += 1
        self.rows[notification.notification_id] = notification

    def count(self) -> int:
        """Number of distinct notifications users can see."""
        return len(self.rows)


@dataclass
class CrashPlan:
    """Crash right after the N-th inbox write of this run (before its ack)."""
    after_writes: int | None = None
    writes_done: int = 0

    def note_write(self) -> None:
        """Count a finished write and crash if this is the planned one."""
        self.writes_done += 1
        if self.after_writes is not None and self.writes_done == self.after_writes:
            raise SubscriberCrashed(f"crashed after write {self.writes_done}")


# --- the original subscriber: ack first, process later -------------------------
def naive_handle_batch(broker: Broker, inbox: Inbox, crash: CrashPlan) -> int:
    """Original code: ack the whole batch on receipt, then write each notification."""
    batch = broker.receive(BATCH_SIZE)
    # The ack felt safe because the batch was "in our hands" - but only in memory.
    for notification in batch:
        broker.ack(notification.notification_id)
    for notification in batch:
        inbox.write(notification)
        crash.note_write()
    return len(batch)


# --- the fix: process durably, then ack ---------------------------------------
def handle_batch(broker: Broker, inbox: Inbox, crash: CrashPlan) -> int:
    """Write each notification durably, and only then acknowledge it."""
    batch = broker.receive(BATCH_SIZE)
    for notification in batch:
        inbox.write(notification)
        crash.note_write()
        broker.ack(notification.notification_id)
    return len(batch)


BatchHandler = Callable[["Broker", "Inbox", "CrashPlan"], int]


def run_subscriber(broker: Broker, inbox: Inbox, handler: BatchHandler,
                   crash_after_writes: int | None) -> int:
    """Drain the queue with ``handler``, restarting once if the subscriber crashes.

    Returns the number of crashes. On a crash the connection drops, so the
    broker requeues whatever was still unacked, and a fresh process continues.
    """
    crashes = 0
    crash = CrashPlan(crash_after_writes)
    while broker.queue:
        try:
            handler(broker, inbox, crash)
        except SubscriberCrashed:
            crashes += 1
            broker.subscriber_disconnected()
            crash = CrashPlan(None)  # the restarted process does not crash again
    return crashes


def publish_notifications(broker: Broker, count: int) -> None:
    """Queue ``count`` "your order has shipped" notifications."""
    for number in range(count):
        broker.publish(Notification(f"n-{number}", f"user-{number % 97}", "Your order has shipped"))
