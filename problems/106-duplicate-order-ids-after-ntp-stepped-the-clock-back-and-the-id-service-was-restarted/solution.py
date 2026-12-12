"""Snowflake IDs that stay unique when the clock steps back and the process restarts.

An order-ID generator built IDs from the wall clock and guarded against the
clock going backwards only with an in-memory "last timestamp". When NTP
stepped the clock back 2 seconds, the guard refused to issue IDs, health checks
failed and the process was restarted. The new process had no memory of the
timestamps already used, so it issued the same IDs a second time.

The fix keeps a durable high-water mark: before using timestamps beyond the
reserved range, the generator persists "reserved up to T + 1 s". A restarted
generator never goes below that mark. Inside one process, a backwards clock no
longer causes errors either: the generator keeps the last timestamp, keeps
counting the sequence, and borrows the next millisecond when it runs out.
"""
from __future__ import annotations

TIMESTAMP_SHIFT = 22                     # | 41-bit ms | 10-bit worker | 12-bit sequence |
WORKER_SHIFT = 12
MAX_SEQUENCE = (1 << 12) - 1             # 4,095: last sequence number within one millisecond
RESERVATION_MS = 1_000                   # persist the high-water mark once per second, not per ID
MAX_AHEAD_OF_CLOCK_MS = 10_000           # beyond this the clock is broken: fail loudly


class ClockMovedBackwards(Exception):
    """The naive generator refuses to issue IDs while the clock is behind."""


class ClockTooFarBehind(Exception):
    """The fixed generator would have to run more than MAX_AHEAD_OF_CLOCK_MS ahead."""


class FakeClock:
    """Wall clock in milliseconds that tests can move forwards and backwards."""

    def __init__(self, start_ms: int) -> None:
        self.now_ms = start_ms

    def read_ms(self) -> int:
        """Current wall-clock time."""
        return self.now_ms


class DurableStore:
    """Stand-in for a file, database row or etcd key that survives restarts."""

    def __init__(self) -> None:
        self.reserved_until_ms = 0
        self.write_count = 0

    def save_reserved_until(self, timestamp_ms: int) -> None:
        """Persist the highest timestamp this worker may have used."""
        self.reserved_until_ms = timestamp_ms
        self.write_count += 1


def compose_id(timestamp_ms: int, worker_id: int, sequence: int) -> int:
    """Pack the three fields into one 64-bit integer."""
    return (timestamp_ms << TIMESTAMP_SHIFT) | (worker_id << WORKER_SHIFT) | sequence


class NaiveIdGenerator:
    """Original: wall clock plus an in-memory guard that is lost on restart."""

    def __init__(self, worker_id: int, clock: FakeClock) -> None:
        self.worker_id = worker_id
        self.clock = clock
        self.last_timestamp_ms = -1
        self.sequence = 0

    def next_id(self) -> int:
        """Issue an ID, or refuse if the clock is behind the last one issued."""
        now_ms = self.clock.read_ms()
        if now_ms < self.last_timestamp_ms:
            raise ClockMovedBackwards(f"clock is {self.last_timestamp_ms - now_ms} ms behind")
        if now_ms == self.last_timestamp_ms:
            self.sequence += 1
        else:
            self.sequence = 0
        self.last_timestamp_ms = now_ms
        return compose_id(now_ms, self.worker_id, self.sequence)


class MonotonicIdGenerator:
    """Fix: never reuses a timestamp, across clock steps and across restarts."""

    def __init__(self, worker_id: int, clock: FakeClock, store: DurableStore) -> None:
        self.worker_id = worker_id
        self.clock = clock
        self.store = store
        # A previous process may have used any timestamp up to the reserved mark,
        # so start strictly above it, even if the wall clock reads earlier.
        self.last_timestamp_ms = store.reserved_until_ms
        self.sequence = MAX_SEQUENCE

    def next_id(self) -> int:
        """Issue the next ID; strictly greater than every ID issued before."""
        timestamp_ms = self.choose_timestamp()
        self.reserve_through(timestamp_ms)
        return compose_id(timestamp_ms, self.worker_id, self.sequence)

    def choose_timestamp(self) -> int:
        """Use the clock when it moved forward, otherwise continue the last millisecond."""
        now_ms = self.clock.read_ms()
        if now_ms > self.last_timestamp_ms:
            self.last_timestamp_ms = now_ms
            self.sequence = 0
            return now_ms
        # Clock stood still or went backwards: keep counting in the last millisecond.
        if self.sequence < MAX_SEQUENCE:
            self.sequence += 1
            return self.last_timestamp_ms
        # Sequence exhausted: borrow the next millisecond instead of waiting.
        self.last_timestamp_ms += 1
        self.sequence = 0
        if self.last_timestamp_ms - now_ms > MAX_AHEAD_OF_CLOCK_MS:
            raise ClockTooFarBehind(f"{self.last_timestamp_ms - now_ms} ms ahead of the clock")
        return self.last_timestamp_ms

    def reserve_through(self, timestamp_ms: int) -> None:
        """Persist a high-water mark before using a timestamp beyond the old one."""
        if timestamp_ms > self.store.reserved_until_ms:
            # Reserve a whole second ahead so the store is written about once per second.
            self.store.save_reserved_until(timestamp_ms + RESERVATION_MS)


def run_incident(make_generator, ids_per_ms: int, total_ms: int, step_at_ms: int,
                 step_back_ms: int) -> list[int]:
    """Generate IDs on a fake clock; at step_at_ms the clock steps back.

    make_generator(clock) builds a fresh generator, which is also how a restart
    is modelled: when a generator raises ClockMovedBackwards, the process is
    restarted and the request is retried on the new generator.
    """
    clock = FakeClock(start_ms=1_700_000_000_000)
    generator = make_generator(clock)
    issued: list[int] = []
    for elapsed_ms in range(total_ms):
        if elapsed_ms == step_at_ms:
            clock.now_ms -= step_back_ms
        for _ in range(ids_per_ms):
            try:
                issued.append(generator.next_id())
            except ClockMovedBackwards:
                # Health check fails, the orchestrator restarts the process.
                generator = make_generator(clock)
                issued.append(generator.next_id())
        clock.now_ms += 1
    return issued


def count_duplicates(ids: list[int]) -> int:
    """How many issued IDs repeat an earlier one."""
    return len(ids) - len(set(ids))


def is_strictly_increasing(ids: list[int]) -> bool:
    """True if every ID is larger than the one before (IDs stay time-sortable)."""
    for index in range(1, len(ids)):
        if ids[index] <= ids[index - 1]:
            return False
    return True
