import unittest

from solution import (MAX_AHEAD_OF_CLOCK_MS, MAX_SEQUENCE, RESERVATION_MS, ClockMovedBackwards,
                      ClockTooFarBehind, DurableStore, FakeClock, MonotonicIdGenerator,
                      NaiveIdGenerator, count_duplicates, is_strictly_increasing, run_incident)

WORKER_ID = 7
START_MS = 1_700_000_000_000


def incident_ids(make_generator) -> list[int]:
    """3 IDs per ms for 5 s; the clock steps back 2 s after 3 s."""
    return run_incident(make_generator, ids_per_ms=3, total_ms=5_000, step_at_ms=3_000,
                        step_back_ms=2_000)


def issue(generator, count: int) -> list[int]:
    """Issue `count` IDs from one generator without moving the clock."""
    return [generator.next_id() for _ in range(count)]


class ReproduceProblem(unittest.TestCase):
    def test_naive_generator_refuses_ids_while_clock_is_behind(self):
        clock = FakeClock(START_MS)
        generator = NaiveIdGenerator(WORKER_ID, clock)
        generator.next_id()
        clock.now_ms -= 2_000
        with self.assertRaises(ClockMovedBackwards):
            generator.next_id()

    def test_restart_after_clock_step_issues_6000_duplicate_ids(self):
        ids = incident_ids(lambda clock: NaiveIdGenerator(WORKER_ID, clock))
        self.assertEqual(len(ids), 15_000)
        self.assertEqual(count_duplicates(ids), 6_000)

    def test_ids_are_no_longer_time_sortable_after_restart(self):
        ids = incident_ids(lambda clock: NaiveIdGenerator(WORKER_ID, clock))
        self.assertFalse(is_strictly_increasing(ids))


class FixWithinOneProcess(unittest.TestCase):
    def test_incident_produces_no_duplicates_or_errors(self):
        store = DurableStore()
        ids = incident_ids(lambda clock: MonotonicIdGenerator(WORKER_ID, clock, store))
        self.assertEqual(count_duplicates(ids), 0)
        self.assertTrue(is_strictly_increasing(ids))

    def test_store_is_written_about_once_per_second_not_per_id(self):
        store = DurableStore()
        incident_ids(lambda clock: MonotonicIdGenerator(WORKER_ID, clock, store))
        self.assertEqual(store.write_count, 3)

    def test_exhausted_sequence_borrows_the_next_millisecond(self):
        clock = FakeClock(START_MS)
        generator = MonotonicIdGenerator(WORKER_ID, clock, DurableStore())
        ids = issue(generator, MAX_SEQUENCE + 2)
        self.assertEqual(generator.last_timestamp_ms, START_MS + 1)
        self.assertTrue(is_strictly_increasing(ids))

    def test_clock_far_behind_fails_loudly_instead_of_drifting_forever(self):
        clock = FakeClock(START_MS)
        generator = MonotonicIdGenerator(WORKER_ID, clock, DurableStore())
        generator.next_id()
        clock.now_ms -= MAX_AHEAD_OF_CLOCK_MS
        with self.assertRaises(ClockTooFarBehind):
            issue(generator, MAX_SEQUENCE + 1)


class FixAcrossRestarts(unittest.TestCase):
    def test_restarted_generator_continues_above_persisted_mark(self):
        clock = FakeClock(START_MS)
        store = DurableStore()
        before_restart = issue(MonotonicIdGenerator(WORKER_ID, clock, store), 100)
        clock.now_ms -= 2_000
        after_restart = issue(MonotonicIdGenerator(WORKER_ID, clock, store), 100)
        self.assertGreater(after_restart[0], before_restart[-1])
        self.assertEqual(count_duplicates(before_restart + after_restart), 0)

    def test_restart_without_the_durable_mark_would_duplicate(self):
        clock = FakeClock(START_MS)
        before_restart = issue(MonotonicIdGenerator(WORKER_ID, clock, DurableStore()), 100)
        # A fresh, empty store is what an in-memory guard amounts to after a restart;
        # the clock reads the same millisecond again, as it does after a step back.
        lost_memory = MonotonicIdGenerator(WORKER_ID, clock, DurableStore())
        self.assertEqual(count_duplicates(before_restart + issue(lost_memory, 100)), 100)

    def test_mark_is_reserved_one_second_ahead_of_the_id_used(self):
        store = DurableStore()
        MonotonicIdGenerator(WORKER_ID, FakeClock(START_MS), store).next_id()
        self.assertEqual(store.reserved_until_ms, START_MS + RESERVATION_MS)


if __name__ == "__main__":
    unittest.main()
