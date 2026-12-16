"""Keep windowed stream results flowing when one partition has no traffic.

A streaming job counts orders per minute across several partitions. It closes a
minute when its watermark passes it, and the watermark is the smallest event
time reached by any partition. One partition went quiet at night, its time
stood still, and no minute was closed for the whole platform. Here a partition
that has been silent for a while is treated as idle and no longer holds the
watermark back.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

WINDOW_SECONDS = 60
IDLE_AFTER_SECONDS = 30


@dataclass
class Partition:
    """Progress of one input partition."""
    max_event_time: float = -math.inf  # newest event seen so far
    last_arrival: float = 0.0          # when that partition last sent anything


@dataclass(frozen=True)
class ClosedWindow:
    start: int
    count: int


def window_start(event_time: float) -> int:
    """The minute an event belongs to: 125 -> 120."""
    return int(event_time // WINDOW_SECONDS) * WINDOW_SECONDS


@dataclass
class WindowCounter:
    """Counts events per minute over all partitions.

    idle_after=None gives the original behaviour: every partition always counts.
    """
    partition_count: int
    started_at: float = 0.0
    idle_after: float | None = IDLE_AFTER_SECONDS
    watermark: float = -math.inf
    late_events: int = 0
    partitions: list[Partition] = field(init=False)
    open_windows: dict[int, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.partitions = []
        for _ in range(self.partition_count):
            # A partition that never sends anything becomes idle too.
            self.partitions.append(Partition(last_arrival=self.started_at))

    def add(self, partition_id: int, event_time: float, now: float) -> None:
        """Count one event that arrived at `now`."""
        partition = self.partitions[partition_id]
        partition.max_event_time = max(partition.max_event_time, event_time)
        partition.last_arrival = now
        start = window_start(event_time)
        if start + WINDOW_SECONDS <= self.watermark:
            # This minute was already published. Count the loss so it is visible.
            self.late_events += 1
            return
        self.open_windows[start] = self.open_windows.get(start, 0) + 1

    def _is_active(self, partition: Partition, now: float) -> bool:
        """An idle partition has sent nothing for `idle_after` seconds."""
        if self.idle_after is None:
            return True
        return now - partition.last_arrival < self.idle_after

    def _advance_watermark(self, now: float) -> None:
        """Move the watermark to the slowest active partition, never backwards."""
        active_times = []
        for partition in self.partitions:
            if self._is_active(partition, now):
                active_times.append(partition.max_event_time)
        # With no active partition nothing is known about time, so do not move.
        if active_times:
            self.watermark = max(self.watermark, min(active_times))

    def close_windows(self, now: float) -> list[ClosedWindow]:
        """Publish every minute that the watermark has passed. Call this regularly."""
        self._advance_watermark(now)
        closed = []
        for start in sorted(self.open_windows):
            if start + WINDOW_SECONDS <= self.watermark:
                closed.append(ClosedWindow(start, self.open_windows.pop(start)))
        return closed
