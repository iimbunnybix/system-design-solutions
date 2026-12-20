import unittest

from solution import (MAX_BACKWARD_WAIT_MS, MAX_SEQUENCE, ClockMovedBackwardsError,
                      IdGenerator, NaiveIdGenerator, compose_id)

WORKER_ID = 3
IMPORT_SIZE = 60_000
# The import loop can mint about 6,000 IDs per millisecond on a fast machine.
IDS_PER_MS_DURING_IMPORT = 6_000


class FastMachineClock:
    """Fake clock that moves forward 1 ms after every `reads_per_ms` reads.

    That models a tight loop asking for IDs faster than the clock ticks.
    sleep_until jumps straight to the target, so tests never really sleep.
    """

    def __init__(self, reads_per_ms: int, start_ms: int = 1_000) -> None:
        self.reads_per_ms = reads_per_ms
        self.current_ms = start_ms
        self.reads_this_ms = 0
        self.sleeps = 0

    def now_ms(self) -> int:
        if self.reads_this_ms == self.reads_per_ms:
            self.current_ms += 1
            self.reads_this_ms = 0
        self.reads_this_ms += 1
        return self.current_ms

    def sleep_until(self, target_ms: int) -> None:
        self.sleeps += 1
        if self.current_ms < target_ms:
            self.current_ms = target_ms
            self.reads_this_ms = 0


class SettableClock:
    """Fake clock whose time only changes when the test sets it."""

    def __init__(self, start_ms: int) -> None:
        self.current_ms = start_ms

    def now_ms(self) -> int:
        return self.current_ms

    def sleep_until(self, target_ms: int) -> None:
        self.current_ms = max(self.current_ms, target_ms)


def mint(generator, count: int) -> list[int]:
    return [generator.next_id() for _ in range(count)]


def duplicate_count(ids: list[int]) -> int:
    return len(ids) - len(set(ids))


class ReproduceProblem(unittest.TestCase):
    def test_bulk_import_mints_duplicate_ids(self):
        clock = FastMachineClock(IDS_PER_MS_DURING_IMPORT)
        ids = mint(NaiveIdGenerator(WORKER_ID, clock), IMPORT_SIZE)
        # Every ms, IDs 4097..6000 reuse sequence numbers 0..1903.
        self.assertEqual(duplicate_count(ids), 10 * (IDS_PER_MS_DURING_IMPORT - MAX_SEQUENCE - 1))

    def test_4097th_id_of_a_millisecond_equals_the_first(self):
        ids = mint(NaiveIdGenerator(WORKER_ID, SettableClock(1_000)), MAX_SEQUENCE + 2)
        self.assertEqual(ids[-1], ids[0])

    def test_4096_ids_in_one_millisecond_are_still_fine(self):
        ids = mint(NaiveIdGenerator(WORKER_ID, SettableClock(1_000)), MAX_SEQUENCE + 1)
        self.assertEqual(duplicate_count(ids), 0)


class FixWaitForNextMillisecond(unittest.TestCase):
    def test_bulk_import_ids_are_all_unique(self):
        clock = FastMachineClock(IDS_PER_MS_DURING_IMPORT)
        ids = mint(IdGenerator(WORKER_ID, clock), IMPORT_SIZE)
        self.assertEqual(duplicate_count(ids), 0)

    def test_ids_are_strictly_increasing(self):
        ids = mint(IdGenerator(WORKER_ID, FastMachineClock(IDS_PER_MS_DURING_IMPORT)), IMPORT_SIZE)
        self.assertTrue(all(earlier < later for earlier, later in zip(ids, ids[1:])))

    def test_4097th_id_moves_to_the_next_millisecond(self):
        generator = IdGenerator(WORKER_ID, SettableClock(1_000))
        ids = mint(generator, MAX_SEQUENCE + 2)
        self.assertEqual(ids[-1], compose_id(1_001, WORKER_ID, 0))

    def test_waits_only_when_the_sequence_is_exhausted(self):
        clock = FastMachineClock(IDS_PER_MS_DURING_IMPORT)
        mint(IdGenerator(WORKER_ID, clock), IMPORT_SIZE)
        # 60,000 IDs need ceil(60,000 / 4,096) = 15 milliseconds: 14 waits.
        self.assertEqual(clock.sleeps, 14)

    def test_slow_traffic_never_waits(self):
        clock = FastMachineClock(reads_per_ms=100)
        mint(IdGenerator(WORKER_ID, clock), 5_000)
        self.assertEqual(clock.sleeps, 0)


class FixClockMovingBackwards(unittest.TestCase):
    def test_small_backward_step_is_waited_out_without_duplicates(self):
        clock = SettableClock(1_000)
        generator = IdGenerator(WORKER_ID, clock)
        before = mint(generator, 10)
        clock.current_ms = 1_000 - MAX_BACKWARD_WAIT_MS
        after = mint(generator, 10)
        self.assertEqual(duplicate_count(before + after), 0)

    def test_large_backward_jump_is_refused(self):
        clock = SettableClock(1_000)
        generator = IdGenerator(WORKER_ID, clock)
        generator.next_id()
        clock.current_ms = 1_000 - MAX_BACKWARD_WAIT_MS - 1
        with self.assertRaises(ClockMovedBackwardsError):
            generator.next_id()


class EdgeCases(unittest.TestCase):
    def test_worker_id_out_of_range_is_rejected(self):
        with self.assertRaises(ValueError):
            IdGenerator(1024, SettableClock(0))

    def test_different_workers_never_collide_in_the_same_millisecond(self):
        first = mint(IdGenerator(1, SettableClock(1_000)), 100)
        second = mint(IdGenerator(2, SettableClock(1_000)), 100)
        self.assertEqual(set(first) & set(second), set())


if __name__ == "__main__":
    unittest.main()
