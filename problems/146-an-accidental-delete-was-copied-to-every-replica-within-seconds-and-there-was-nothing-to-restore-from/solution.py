"""Recover from a bad DELETE that replication copied everywhere.

The customer database had a primary and two replicas that applied every
change within a second. The team treated the replicas as the backup. When a
migration ran a DELETE without a WHERE clause, every replica deleted the same
rows a moment later, so there was no copy left to restore from.

The fix adds two things replication alone does not give: a delayed replica
that applies the change log a fixed time behind (so a bad change can be seen
and the replica paused before it applies it), and point-in-time recovery that
replays a retained change log onto a snapshot up to just before the bad
transaction.
"""
from __future__ import annotations

from dataclasses import dataclass, field

PUT = "put"
DELETE = "delete"
DELAYED_REPLICA_LAG_SECONDS = 60 * 60       # one hour to notice a mistake
LOG_RETENTION_SECONDS = 7 * 24 * 60 * 60    # a week of change log is kept


class FakeClock:
    """A clock the tests move by hand."""

    def __init__(self, now: float = 0.0) -> None:
        self.now = now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@dataclass(frozen=True)
class LogEntry:
    sequence: int
    committed_at: float
    transaction_id: str
    operation: str
    key: str
    value: str | None


def apply_entry(rows: dict[str, str], entry: LogEntry) -> None:
    """Apply one change to a table (a dict of key -> value)."""
    if entry.operation == PUT:
        rows[entry.key] = entry.value or ""
    elif entry.operation == DELETE:
        rows.pop(entry.key, None)
    else:
        raise ValueError(f"unknown operation {entry.operation!r}")


@dataclass
class Primary:
    """The writable database; every committed change goes to its change log."""
    clock: FakeClock
    rows: dict[str, str] = field(default_factory=dict)
    log: list[LogEntry] = field(default_factory=list)

    def commit(self, transaction_id: str, changes: list[tuple[str, str, str | None]]) -> None:
        """Commit a transaction of (operation, key, value) changes."""
        for operation, key, value in changes:
            entry = LogEntry(len(self.log) + 1, self.clock.now, transaction_id,
                             operation, key, value)
            apply_entry(self.rows, entry)
            self.log.append(entry)

    def delete_all(self, transaction_id: str) -> None:
        """The accidental "DELETE FROM customers" with no WHERE clause."""
        changes = [(DELETE, key, None) for key in sorted(self.rows)]
        self.commit(transaction_id, changes)

    def expire_old_log(self) -> None:
        """Drop log entries older than the retention window."""
        cutoff = self.clock.now - LOG_RETENTION_SECONDS
        self.log = [entry for entry in self.log if entry.committed_at >= cutoff]


@dataclass
class Replica:
    """A copy that applies the primary's log, optionally a fixed time behind."""
    lag_seconds: float = 0.0
    rows: dict[str, str] = field(default_factory=dict)
    applied_sequence: int = 0
    paused: bool = False

    def catch_up(self, primary_log: list[LogEntry], now: float) -> None:
        """Apply every entry that is at least ``lag_seconds`` old."""
        if self.paused:
            return
        apply_up_to = now - self.lag_seconds
        for entry in primary_log:
            if entry.sequence <= self.applied_sequence:
                continue
            # The log is in commit order, so the first entry that is too new
            # means every later one is too new as well.
            if entry.committed_at > apply_up_to:
                break
            apply_entry(self.rows, entry)
            self.applied_sequence = entry.sequence

    def roll_forward_until(self, primary_log: list[LogEntry], bad_transaction_id: str) -> None:
        """Apply the remaining good changes, stopping just before the bad transaction.

        Used on a paused delayed replica: it then matches the primary as it was
        a moment before the mistake and can be promoted or copied back.
        """
        for entry in primary_log:
            if entry.sequence <= self.applied_sequence:
                continue
            if entry.transaction_id == bad_transaction_id:
                break
            apply_entry(self.rows, entry)
            self.applied_sequence = entry.sequence

    def pause(self) -> None:
        """Stop applying changes, the first thing to do when a bad change is spotted."""
        self.paused = True


# --- the original setup: replicas only -----------------------------------------
def naive_replicas() -> list[Replica]:
    """Original design: two replicas that apply changes as fast as they can."""
    return [Replica(), Replica()]


# --- the fix: snapshot + retained log = point-in-time recovery -----------------
@dataclass(frozen=True)
class Snapshot:
    taken_at: float
    last_sequence: int
    rows: dict[str, str]


def take_snapshot(primary: Primary) -> Snapshot:
    """A nightly full copy; together with the log it allows recovery to any point."""
    last_sequence = primary.log[-1].sequence if primary.log else 0
    return Snapshot(primary.clock.now, last_sequence, dict(primary.rows))


def first_sequence_of(log: list[LogEntry], transaction_id: str) -> int:
    """Sequence number where a transaction starts; it must still be in the log."""
    for entry in log:
        if entry.transaction_id == transaction_id:
            return entry.sequence
    raise LookupError(f"transaction {transaction_id!r} is not in the retained log")


def restore_before_transaction(snapshot: Snapshot, log: list[LogEntry],
                               bad_transaction_id: str) -> dict[str, str]:
    """Rebuild the table as it was just before ``bad_transaction_id`` committed."""
    stop_at = first_sequence_of(log, bad_transaction_id)
    if stop_at <= snapshot.last_sequence:
        raise LookupError("the snapshot already contains the bad transaction")
    # Every change between the snapshot and the bad transaction must still be
    # in the log; a gap would silently lose writes.
    needed_first = snapshot.last_sequence + 1
    if not log or log[0].sequence > needed_first:
        raise LookupError("change log no longer reaches back to the snapshot")
    rows = dict(snapshot.rows)
    for entry in log:
        if entry.sequence <= snapshot.last_sequence:
            continue
        if entry.sequence >= stop_at:
            break
        apply_entry(rows, entry)
    return rows


def changes_after_transaction(log: list[LogEntry], bad_transaction_id: str) -> list[LogEntry]:
    """Good changes committed after the bad one; these need a manual review to re-apply."""
    stop_at = first_sequence_of(log, bad_transaction_id)
    later = []
    for entry in log:
        if entry.sequence > stop_at and entry.transaction_id != bad_transaction_id:
            later.append(entry)
    return later
