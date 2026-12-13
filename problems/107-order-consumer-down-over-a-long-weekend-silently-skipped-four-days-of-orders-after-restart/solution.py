"""A consumer that was down longer than the log's retention silently skipped everything.

Orders flow through a Kafka-style log kept for 72 hours. The fulfilment
consumer crashed on a Friday evening and was restarted on Tuesday, 96 hours
later. Its committed offset had been deleted by retention, so the broker
answered "offset out of range", and the consumer's reset policy ("latest")
jumped to the end of the log, skipping both the deleted orders and the 72
hours that were still there. The fix resets to the earliest retained offset,
records the unrecoverable gap loudly, and alerts on consumer lag age long
before retention can delete unread data.
"""
from __future__ import annotations

from dataclasses import dataclass, field

RETENTION_HOURS = 72
LAG_ALERT_FRACTION = 0.5   # page when unread data is half-way to being deleted
ORDERS_PER_HOUR = 60


class OffsetOutOfRange(Exception):
    """The requested offset is older than the oldest retained message."""


@dataclass
class Message:
    offset: int
    produced_at_hour: float


class RetainedLog:
    """Append-only log that deletes messages older than the retention period."""

    def __init__(self, retention_hours: float = RETENTION_HOURS):
        self.retention_hours = retention_hours
        self.messages: list[Message] = []
        self.next_offset = 0

    def append(self, now_hour: float) -> None:
        self.messages.append(Message(self.next_offset, now_hour))
        self.next_offset += 1

    def apply_retention(self, now_hour: float) -> None:
        """Delete messages older than the retention period, as the broker does."""
        cutoff = now_hour - self.retention_hours
        while self.messages and self.messages[0].produced_at_hour < cutoff:
            self.messages.pop(0)

    def earliest_offset(self) -> int:
        return self.messages[0].offset if self.messages else self.next_offset

    def read_from(self, offset: int) -> list[Message]:
        if offset < self.earliest_offset():
            raise OffsetOutOfRange(offset)
        start = offset - self.earliest_offset()
        return self.messages[start:]


@dataclass
class ConsumerReport:
    processed: int = 0
    skipped_but_retained: int = 0
    lost_to_retention: int = 0
    alerts: list[str] = field(default_factory=list)


def naive_resume(log: RetainedLog, committed_offset: int) -> ConsumerReport:
    """Original consumer: auto.offset.reset=latest on out-of-range."""
    report = ConsumerReport()
    try:
        report.processed = len(log.read_from(committed_offset))
    except OffsetOutOfRange:
        # Bug: jumping to the end also skips everything that is still retained.
        report.lost_to_retention = log.earliest_offset() - committed_offset
        report.skipped_but_retained = log.next_offset - log.earliest_offset()
    return report


def safe_resume(log: RetainedLog, committed_offset: int) -> ConsumerReport:
    """Fixed consumer: resume from the oldest retained message and report the gap."""
    report = ConsumerReport()
    start = committed_offset
    if committed_offset < log.earliest_offset():
        start = log.earliest_offset()
        report.lost_to_retention = start - committed_offset
        # Never silent: someone must replay these from the source of truth.
        report.alerts.append(
            f"DATA LOSS: offsets {committed_offset}..{start - 1} deleted before consumption")
    report.processed = len(log.read_from(start))
    return report


def lag_age_hours(log: RetainedLog, committed_offset: int, now_hour: float) -> float:
    """How old the oldest unread message is; 0 when the consumer is caught up."""
    for message in log.messages:
        if message.offset >= committed_offset:
            return now_hour - message.produced_at_hour
    return 0.0


def lag_alert_needed(log: RetainedLog, committed_offset: int, now_hour: float) -> bool:
    """Page while there is still time to fix the consumer before retention deletes data."""
    threshold = log.retention_hours * LAG_ALERT_FRACTION
    return lag_age_hours(log, committed_offset, now_hour) >= threshold


def outage(down_hours: int) -> tuple[RetainedLog, int, float | None]:
    """Run a day of healthy traffic, then a consumer outage of `down_hours`.

    Returns the log, the offset committed when the consumer died, and the hour
    at which the lag-age alert would first have fired (None if never).
    """
    log = RetainedLog()
    for order_index in range(24 * ORDERS_PER_HOUR):
        log.append(order_index / ORDERS_PER_HOUR)
    committed = log.next_offset
    first_alert_hour = None
    for hours_down in range(1, down_hours + 1):
        now = 24 + hours_down
        for minute in range(ORDERS_PER_HOUR):
            log.append(now - 1 + minute / ORDERS_PER_HOUR)
        log.apply_retention(now)
        if first_alert_hour is None and lag_alert_needed(log, committed, now):
            first_alert_hour = hours_down
    return log, committed, first_alert_hour
