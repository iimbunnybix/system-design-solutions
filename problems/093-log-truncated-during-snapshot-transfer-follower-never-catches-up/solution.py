"""Let a rebuilt replica catch up instead of re-downloading snapshots forever.

A replicated log keeps only the newest RETAINED_ENTRIES entries. A replica
that is far behind first downloads a snapshot of the leader's state at log
index S, then replays entries S+1, S+2, ... from the leader's log. When the
snapshot takes longer to transfer than the log's retention window, entry S+1
is already deleted by the time the download finishes, so the leader sends
another snapshot, which is also too old when it lands, and so on forever.

The fix: while a replica is catching up, the leader "pins" the log at that
replica's position and never truncates past it. A cap on pinned entries
protects the leader's disk; if the cap is hit, the pin is dropped and the
catch-up is reported as failed instead of filling the disk.
"""
from __future__ import annotations

from dataclasses import dataclass, field

APPEND_PER_SECOND = 2_000           # writes the cluster commits each second
RETAINED_ENTRIES = 100_000          # newest entries kept after truncation (50 s)
SNAPSHOT_TRANSFER_SECONDS = 120     # time to copy one snapshot to the replica
CATCHUP_PER_SECOND = 10_000         # entries the replica can replay per second
MAX_PINNED_ENTRIES = 1_000_000      # most entries a pin may hold back (disk budget)
GIVE_UP_AFTER_SECONDS = 3_600       # simulation length


@dataclass
class LeaderLog:
    """The leader's log: entries first_index..head_index are still on disk."""
    head_index: int = 0
    first_index: int = 1
    pins: dict[str, int] = field(default_factory=dict)   # replica -> last index it has
    dropped_pins: int = 0

    def append(self, count: int) -> None:
        """Commit `count` new entries."""
        self.head_index += count

    def truncate(self, honour_pins: bool) -> None:
        """Delete old entries, keeping the retention window and any pinned entries."""
        self._drop_pins_over_budget()
        keep_from = self.head_index - RETAINED_ENTRIES + 1
        if honour_pins:
            for pinned_index in self.pins.values():
                # The replica still needs the entry right after the one it has.
                keep_from = min(keep_from, pinned_index + 1)
        self.first_index = max(self.first_index, keep_from)

    def _drop_pins_over_budget(self) -> None:
        """Give up on a pin that holds back too much log, to protect the disk."""
        for replica, pinned_index in list(self.pins.items()):
            if self.head_index - pinned_index > MAX_PINNED_ENTRIES:
                del self.pins[replica]
                self.dropped_pins += 1

    def has_entry(self, index: int) -> bool:
        """True if entry `index` is still on disk (or not written yet)."""
        return index >= self.first_index


@dataclass
class CatchUpResult:
    caught_up_at_seconds: int | None   # None: still behind when the simulation ended
    snapshots_sent: int
    largest_log_entries: int           # most entries the leader held on disk at once


@dataclass
class Replica:
    """Progress of the replica being rebuilt."""
    name: str = "replica-3"
    last_index: int = 0                 # last entry the replica has applied
    snapshot_index: int | None = None   # index of the snapshot being downloaded
    snapshot_done_at: int = 0


def start_snapshot(leader: LeaderLog, replica: Replica, now: int, use_pin: bool,
                   transfer_seconds: int) -> None:
    """Begin copying a snapshot of the leader's current state."""
    replica.snapshot_index = leader.head_index
    replica.snapshot_done_at = now + transfer_seconds
    if use_pin:
        leader.pins[replica.name] = leader.head_index


def replay_entries(leader: LeaderLog, replica: Replica, use_pin: bool) -> None:
    """Apply up to CATCHUP_PER_SECOND entries from the leader's log."""
    replica.last_index = min(leader.head_index, replica.last_index + CATCHUP_PER_SECOND)
    # Move the pin forward so the leader can delete what the replica already has.
    if use_pin and replica.name in leader.pins:
        leader.pins[replica.name] = replica.last_index


def catch_up(use_pin: bool, transfer_seconds: int = SNAPSHOT_TRANSFER_SECONDS,
             already_written: int = 5_000_000) -> CatchUpResult:
    """Simulate one empty replica catching up with a busy leader, second by second."""
    leader = LeaderLog()
    leader.append(already_written)
    leader.truncate(honour_pins=use_pin)
    replica = Replica()
    snapshots_sent = 0
    largest_log = 0
    for now in range(GIVE_UP_AFTER_SECONDS):
        leader.append(APPEND_PER_SECOND)
        leader.truncate(honour_pins=use_pin)
        largest_log = max(largest_log, leader.head_index - leader.first_index + 1)
        if replica.snapshot_index is not None:
            if now < replica.snapshot_done_at:
                continue
            # Download finished: the replica now holds the leader's state at that index.
            replica.last_index = replica.snapshot_index
            replica.snapshot_index = None
        if not leader.has_entry(replica.last_index + 1):
            # The next entry it needs was deleted: only a fresh snapshot can help.
            start_snapshot(leader, replica, now, use_pin, transfer_seconds)
            snapshots_sent += 1
            continue
        replay_entries(leader, replica, use_pin)
        if replica.last_index == leader.head_index:
            leader.pins.pop(replica.name, None)
            return CatchUpResult(now + 1, snapshots_sent, largest_log)
    return CatchUpResult(None, snapshots_sent, largest_log)


def naive_catch_up() -> CatchUpResult:
    """The original behaviour: truncation ignores replicas that are catching up."""
    return catch_up(use_pin=False)


def pinned_catch_up() -> CatchUpResult:
    """The fix: keep the log from the snapshot's index until the replica has it."""
    return catch_up(use_pin=True)
