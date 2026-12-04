import unittest

from solution import (DEFAULT_GAP_TIMEOUT_SECONDS, SKIP_REASON_BUFFER_FULL,
                      SKIP_REASON_TIMEOUT, ChangeEvent, FakeClock,
                      GapTolerantReorderBuffer, NaiveReorderBuffer, replay,
                      simulate_commits)

TRANSACTIONS = 10_000
ROLLBACK_RATE = 0.01
SECONDS_BETWEEN_COMMITS = 0.01
SEED = 42
TAIL_SECONDS = 10.0


def committed_changes():
    """100 seconds of order changes at 100 commits/s, about 1% rolled back."""
    return simulate_commits(TRANSACTIONS, ROLLBACK_RATE, SECONDS_BETWEEN_COMMITS, SEED)


def event(sequence: int) -> ChangeEvent:
    return ChangeEvent(sequence, f"order-{sequence}")


def sequences(events: list[ChangeEvent]) -> list[int]:
    return [item.sequence for item in events]


def fixed_consumer(**options) -> tuple[FakeClock, GapTolerantReorderBuffer]:
    clock = FakeClock()
    return clock, GapTolerantReorderBuffer(clock, **options)


class ReproduceProblem(unittest.TestCase):
    def test_simulation_has_104_rolled_back_numbers(self):
        self.assertEqual(TRANSACTIONS - len(committed_changes()), 104)

    def test_feed_stalls_at_the_first_rolled_back_number(self):
        consumer = NaiveReorderBuffer()
        delivered = replay(committed_changes(), consumer, None, TAIL_SECONDS)
        self.assertEqual(len(delivered), 62)
        self.assertEqual(consumer.next_sequence, 63)

    def test_every_later_change_piles_up_in_memory(self):
        consumer = NaiveReorderBuffer()
        replay(committed_changes(), consumer, None, TAIL_SECONDS)
        self.assertEqual(len(consumer.pending), 9_834)

    def test_one_missing_number_blocks_everything_after_it(self):
        consumer = NaiveReorderBuffer()
        consumer.receive(event(1))
        for sequence in range(3, 50):
            self.assertEqual(consumer.receive(event(sequence)), [])


class FixGapTimeout(unittest.TestCase):
    def test_every_committed_change_is_delivered(self):
        clock, consumer = fixed_consumer()
        delivered = replay(committed_changes(), consumer, clock, TAIL_SECONDS)
        self.assertEqual(len(delivered), len(committed_changes()))
        self.assertEqual(consumer.pending, {})

    def test_delivery_stays_in_sequence_order(self):
        clock, consumer = fixed_consumer()
        delivered = sequences(replay(committed_changes(), consumer, clock, TAIL_SECONDS))
        self.assertEqual(delivered, sorted(delivered))

    def test_exactly_the_rolled_back_numbers_are_skipped(self):
        clock, consumer = fixed_consumer()
        replay(committed_changes(), consumer, clock, TAIL_SECONDS)
        published = {change.event.sequence for change in committed_changes()}
        skipped = {gap.sequence for gap in consumer.skipped}
        self.assertEqual(skipped, set(range(1, TRANSACTIONS + 1)) - published)

    def test_gap_is_not_skipped_before_its_deadline(self):
        clock, consumer = fixed_consumer()
        consumer.receive(event(2))
        clock.advance(DEFAULT_GAP_TIMEOUT_SECONDS - 0.1)
        self.assertEqual(consumer.poll(), [])

    def test_gap_is_skipped_by_the_timer_without_new_events(self):
        clock, consumer = fixed_consumer()
        consumer.receive(event(2))
        clock.advance(DEFAULT_GAP_TIMEOUT_SECONDS)
        self.assertEqual(sequences(consumer.poll()), [2])
        self.assertEqual(consumer.skipped[0].reason, SKIP_REASON_TIMEOUT)

    def test_slightly_late_event_inside_the_deadline_is_delivered_in_order(self):
        clock, consumer = fixed_consumer()
        consumer.receive(event(2))
        clock.advance(1.0)
        self.assertEqual(sequences(consumer.receive(event(1))), [1, 2])
        self.assertEqual(consumer.skipped, [])

    def test_back_to_back_gaps_do_not_each_wait_a_full_timeout(self):
        clock, consumer = fixed_consumer()
        consumer.receive(event(2))
        consumer.receive(event(4))
        clock.advance(DEFAULT_GAP_TIMEOUT_SECONDS)
        # Both 1 and 3 were overdue for the whole timeout, so both go at once.
        self.assertEqual(sequences(consumer.poll()), [2, 4])


class FixLateAndDuplicateEvents(unittest.TestCase):
    def skip_number_one(self) -> tuple[FakeClock, GapTolerantReorderBuffer]:
        clock, consumer = fixed_consumer()
        consumer.receive(event(2))
        clock.advance(DEFAULT_GAP_TIMEOUT_SECONDS)
        consumer.poll()
        return clock, consumer

    def test_event_arriving_after_its_gap_was_skipped_goes_to_late_events(self):
        _, consumer = self.skip_number_one()
        self.assertEqual(consumer.receive(event(1)), [])
        self.assertEqual(sequences(consumer.late_events), [1])

    def test_redelivered_event_is_ignored_not_reported_as_late(self):
        _, consumer = self.skip_number_one()
        consumer.receive(event(2))
        self.assertEqual(consumer.late_events, [])
        self.assertEqual(consumer.duplicates_ignored, 1)

    def test_late_event_sent_twice_is_reported_once(self):
        _, consumer = self.skip_number_one()
        consumer.receive(event(1))
        consumer.receive(event(1))
        self.assertEqual(len(consumer.late_events), 1)


class FixBoundedBuffer(unittest.TestCase):
    def test_full_buffer_skips_the_gap_without_waiting_for_the_timeout(self):
        clock, consumer = fixed_consumer(max_buffered=3)
        consumer.receive(event(2))
        consumer.receive(event(3))
        self.assertEqual(sequences(consumer.receive(event(4))), [2, 3, 4])
        self.assertEqual(consumer.skipped[0].reason, SKIP_REASON_BUFFER_FULL)

    def test_buffer_never_grows_past_its_limit_in_the_simulation(self):
        clock, consumer = fixed_consumer(max_buffered=100)
        largest = 0
        for change in committed_changes():
            clock.now = change.arrival_time
            consumer.receive(change.event)
            largest = max(largest, len(consumer.pending))
        self.assertLess(largest, 100)

    def test_default_buffer_peaks_at_500_events_in_the_simulation(self):
        clock, consumer = fixed_consumer()
        largest = 0
        for change in committed_changes():
            clock.now = change.arrival_time
            consumer.receive(change.event)
            largest = max(largest, len(consumer.pending))
        self.assertEqual(largest, 500)


if __name__ == "__main__":
    unittest.main()
