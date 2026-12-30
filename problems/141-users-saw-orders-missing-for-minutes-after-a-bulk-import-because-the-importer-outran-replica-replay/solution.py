"""Throttle bulk writes by replica lag so reads from replicas stay fresh.

The app reads from replicas and expects them to be at most a second behind.
A product-catalog import wrote to the primary as fast as the primary would
accept, about four times faster than the replicas could replay the
replication stream. The replicas fell minutes behind, so customers' new
orders and status changes "disappeared" from pages served by replicas.

The fix makes the importer check replica lag before every batch and pause
whenever it is above a target, so bulk work only uses the replay capacity
that live traffic leaves free. Time moves in 1-second steps.
"""
from __future__ import annotations

from dataclasses import dataclass, field

REPLICA_APPLY_ROWS_PER_SECOND = 5_000   # single-threaded replay on the replica
PRIMARY_MAX_IMPORT_ROWS_PER_SECOND = 20_000
BATCH_ROWS = 1_000
MAX_LAG_SECONDS = 1.0                   # what the read path tolerates
MAX_SIMULATED_SECONDS = 3_600


@dataclass
class Replica:
    """Rows written on the primary that the replica has not replayed yet."""
    apply_rows_per_second: int = REPLICA_APPLY_ROWS_PER_SECOND
    backlog_rows: int = 0

    @property
    def lag_seconds(self) -> float:
        """How long the replica needs to catch up at its replay speed."""
        return self.backlog_rows / self.apply_rows_per_second

    def replay_one_second(self) -> None:
        self.backlog_rows = max(0, self.backlog_rows - self.apply_rows_per_second)


@dataclass
class ImportReport:
    seconds_taken: int = 0
    max_lag_seconds: float = 0.0
    seconds_over_lag_target: int = 0
    lag_by_second: list[float] = field(default_factory=list)


def naive_batches(replica: Replica, remaining_rows: int) -> int:
    """Original importer: as many batches as the primary accepts, lag ignored."""
    batches = PRIMARY_MAX_IMPORT_ROWS_PER_SECOND // BATCH_ROWS
    return min(batches, -(-remaining_rows // BATCH_ROWS))


def lag_aware_batches(replica: Replica, remaining_rows: int) -> int:
    """Fixed importer: send a batch only while the replica stays within the lag target.

    The check runs before EVERY batch, so the importer stops as soon as one
    more batch would leave the replica too far behind.
    """
    max_batches = naive_batches(replica, remaining_rows)
    projected_backlog = replica.backlog_rows
    batches = 0
    while batches < max_batches:
        projected_backlog += BATCH_ROWS
        if projected_backlog / replica.apply_rows_per_second > MAX_LAG_SECONDS:
            break
        batches += 1
    return batches


def user_rows_at(second: int, user_rows_per_second: list[int]) -> int:
    """Live traffic for a second; the last value repeats after the list ends."""
    return user_rows_per_second[min(second, len(user_rows_per_second) - 1)]


def run_import(total_rows: int, user_rows_per_second: list[int], lag_aware: bool) -> ImportReport:
    """Simulate the import second by second and record the replica's lag."""
    replica, report = Replica(), ImportReport()
    remaining = total_rows
    choose_batches = lag_aware_batches if lag_aware else naive_batches
    while remaining > 0:
        if report.seconds_taken >= MAX_SIMULATED_SECONDS:
            raise RuntimeError("import did not finish; replica cannot keep up with live traffic")
        # Live traffic is written first: it is never throttled.
        replica.backlog_rows += user_rows_at(report.seconds_taken, user_rows_per_second)
        rows = min(remaining, choose_batches(replica, remaining) * BATCH_ROWS)
        replica.backlog_rows += rows
        remaining -= rows
        # Measured at the worst moment: everything written, nothing replayed.
        record_lag(report, replica.lag_seconds)
        replica.replay_one_second()
    return report


def record_lag(report: ImportReport, lag: float) -> None:
    """Track one second of the import: its lag, the worst lag, time over target."""
    report.seconds_taken += 1
    report.lag_by_second.append(lag)
    report.max_lag_seconds = max(report.max_lag_seconds, lag)
    if lag > MAX_LAG_SECONDS:
        report.seconds_over_lag_target += 1
