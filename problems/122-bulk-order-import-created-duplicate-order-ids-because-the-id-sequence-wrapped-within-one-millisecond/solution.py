"""Snowflake-style ID generator that never wraps its sequence within a millisecond.

Each ID is (milliseconds since epoch, worker id, 12-bit sequence). The sequence
counts IDs minted in the current millisecond, so at most 4096 fit in one. The
original generator wrapped the sequence back to 0 when a bulk import asked for
more than 4096 IDs in the same millisecond, and minted IDs it had already handed
out. This version waits for the next millisecond instead of wrapping, and it
refuses to run when the clock jumps backwards by more than a few milliseconds.
"""
from __future__ import annotations

import time
from typing import Protocol

SEQUENCE_BITS = 12
WORKER_ID_BITS = 10
MAX_SEQUENCE = (1 << SEQUENCE_BITS) - 1  # 4095: the 4096th ID of a millisecond
MAX_WORKER_ID = (1 << WORKER_ID_BITS) - 1

# A small backwards step (e.g. NTP slewing) is cheaper to wait out than to fail on.
MAX_BACKWARD_WAIT_MS = 5

# 2024-01-01T00:00:00Z: a recent custom epoch leaves room for ~69 years of IDs.
CUSTOM_EPOCH_MS = 1_704_067_200_000


class Clock(Protocol):
    """Milliseconds since the custom epoch, plus a way to wait."""

    def now_ms(self) -> int:
        """Current time in milliseconds."""

    def sleep_until(self, target_ms: int) -> None:
        """Block until now_ms() >= target_ms."""


class SystemClock:
    """Real wall clock used in production."""

    def now_ms(self) -> int:
        return time.time_ns() // 1_000_000 - CUSTOM_EPOCH_MS

    def sleep_until(self, target_ms: int) -> None:
        while self.now_ms() < target_ms:
            time.sleep(0.0001)


class ClockMovedBackwardsError(RuntimeError):
    """The clock went back further than we are willing to wait out."""


def compose_id(timestamp_ms: int, worker_id: int, sequence: int) -> int:
    """Pack the three fields into one 63-bit integer."""
    return (timestamp_ms << (WORKER_ID_BITS + SEQUENCE_BITS)) | (worker_id << SEQUENCE_BITS) | sequence


def _check_worker_id(worker_id: int) -> None:
    """Reject worker ids that would overflow into the timestamp bits."""
    if not 0 <= worker_id <= MAX_WORKER_ID:
        raise ValueError(f"worker_id must be 0..{MAX_WORKER_ID}")


class NaiveIdGenerator:
    """Original generator: the sequence silently wraps within a millisecond."""

    def __init__(self, worker_id: int, clock: Clock) -> None:
        _check_worker_id(worker_id)
        self.worker_id = worker_id
        self.clock = clock
        self.last_ms = -1
        self.sequence = 0

    def next_id(self) -> int:
        now = self.clock.now_ms()
        if now == self.last_ms:
            # The bug: after 4095 the mask turns 4096 into 0, reusing sequence
            # numbers that were already issued in this same millisecond.
            self.sequence = (self.sequence + 1) & MAX_SEQUENCE
        else:
            self.sequence = 0
        self.last_ms = now
        return compose_id(now, self.worker_id, self.sequence)


class IdGenerator:
    """Fixed generator: waits for the next millisecond when the sequence is used up."""

    def __init__(self, worker_id: int, clock: Clock) -> None:
        _check_worker_id(worker_id)
        self.worker_id = worker_id
        self.clock = clock
        self.last_ms = -1
        self.sequence = 0

    def next_id(self) -> int:
        """Return a new ID that this worker has never returned before."""
        now = self._current_ms_not_before_last()
        if now == self.last_ms:
            if self.sequence == MAX_SEQUENCE:
                # All 4096 IDs of this millisecond are used: wait it out
                # instead of wrapping. Costs at most ~1 ms per 4096 IDs.
                self.clock.sleep_until(self.last_ms + 1)
                now = self.clock.now_ms()
                self.sequence = 0
            else:
                self.sequence += 1
        else:
            self.sequence = 0
        self.last_ms = now
        return compose_id(now, self.worker_id, self.sequence)

    def _current_ms_not_before_last(self) -> int:
        """Read the clock, waiting out small backward steps and failing on big ones.

        Going back in time would reuse timestamps whose sequences were already
        issued, which is the same duplicate-ID bug by another route.
        """
        now = self.clock.now_ms()
        if now >= self.last_ms:
            return now
        drift = self.last_ms - now
        if drift > MAX_BACKWARD_WAIT_MS:
            raise ClockMovedBackwardsError(f"clock moved back {drift} ms")
        self.clock.sleep_until(self.last_ms)
        return self.clock.now_ms()
