import unittest

from solution import IDLE_AFTER_SECONDS, ClosedWindow, WindowCounter

PARTITION_COUNT = 4
QUIET_PARTITION = 3
QUIET_FROM = 120          # the quiet partition sends nothing from minute 2 on
ONE_HOUR = 3_600


def run_one_hour(counter: WindowCounter) -> list[ClosedWindow]:
    """Every partition sends one event per second; one of them stops after two minutes."""
    closed = []
    for second in range(ONE_HOUR):
        for partition_id in range(PARTITION_COUNT):
            if partition_id == QUIET_PARTITION and second >= QUIET_FROM:
                continue
            counter.add(partition_id, event_time=second, now=second)
        closed.extend(counter.close_windows(now=second))
    return closed


class ReproduceProblem(unittest.TestCase):
    def test_results_stop_for_everybody_when_one_partition_goes_quiet(self):
        counter = WindowCounter(PARTITION_COUNT, idle_after=None)
        closed = run_one_hour(counter)
        self.assertEqual([window.start for window in closed], [0])

    def test_unfinished_minutes_pile_up_in_memory(self):
        counter = WindowCounter(PARTITION_COUNT, idle_after=None)
        run_one_hour(counter)
        self.assertEqual(len(counter.open_windows), 59)


class FixIdlePartition(unittest.TestCase):
    def test_every_finished_minute_is_published(self):
        counter = WindowCounter(PARTITION_COUNT)
        closed = run_one_hour(counter)
        self.assertEqual(len(closed), 59)
        # Only the minute that is still running stays open.
        self.assertEqual(list(counter.open_windows), [ONE_HOUR - 60])

    def test_counts_are_complete_before_and_after_the_partition_goes_quiet(self):
        closed = run_one_hour(WindowCounter(PARTITION_COUNT))
        self.assertEqual(closed[0], ClosedWindow(0, 240))
        self.assertEqual(closed[2], ClosedWindow(120, 180))

    def test_partition_that_never_sends_anything_does_not_block(self):
        counter = WindowCounter(partition_count=2)
        for second in range(0, 121):
            counter.add(0, event_time=second, now=second)
        self.assertEqual(counter.close_windows(now=120),
                         [ClosedWindow(0, 60), ClosedWindow(60, 60)])


class FixSlowPartitionIsStillWaitedFor(unittest.TestCase):
    def test_delayed_but_active_partition_holds_the_window_open(self):
        counter = WindowCounter(partition_count=2)
        counter.add(0, event_time=70, now=70)
        counter.add(1, event_time=10, now=70)  # still sends, but is a minute behind
        self.assertEqual(counter.close_windows(now=71), [])
        counter.add(1, event_time=65, now=72)
        self.assertEqual(counter.close_windows(now=72), [ClosedWindow(0, 1)])

    def test_partition_counts_as_idle_exactly_at_the_limit(self):
        counter = WindowCounter(partition_count=2)
        counter.add(1, event_time=0, now=40)
        limit = 40 + IDLE_AFTER_SECONDS
        counter.add(0, event_time=65, now=limit)
        self.assertEqual(counter.close_windows(now=limit - 1), [])
        self.assertEqual(counter.close_windows(now=limit), [ClosedWindow(0, 1)])


class FixReturningPartition(unittest.TestCase):
    def setUp(self) -> None:
        """Partition 1 was idle while partition 0 moved time forward to 200."""
        self.counter = WindowCounter(partition_count=2)
        self.counter.add(0, event_time=200, now=200)
        self.counter.close_windows(now=200)

    def test_old_events_after_the_break_are_counted_as_late(self):
        self.counter.add(1, event_time=50, now=201)
        self.assertEqual(self.counter.late_events, 1)
        self.assertNotIn(0, self.counter.open_windows)

    def test_watermark_never_moves_backwards(self):
        self.counter.add(1, event_time=50, now=201)
        self.counter.close_windows(now=201)
        self.assertEqual(self.counter.watermark, 200)

    def test_current_events_after_the_break_are_counted_normally(self):
        self.counter.add(1, event_time=201, now=201)
        self.assertEqual(self.counter.open_windows, {180: 2})

    def test_watermark_stands_still_when_every_partition_is_idle(self):
        self.assertEqual(self.counter.close_windows(now=10_000), [])
        self.assertEqual(self.counter.watermark, 200)


if __name__ == "__main__":
    unittest.main()
