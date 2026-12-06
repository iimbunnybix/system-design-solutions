import unittest

from solution import (APPEND_PER_SECOND, MAX_PINNED_ENTRIES, RETAINED_ENTRIES, LeaderLog,
                      catch_up, naive_catch_up, pinned_catch_up)

# Retention holds 100,000 / 2,000 = 50 seconds of writes.
RETENTION_SECONDS = RETAINED_ENTRIES // APPEND_PER_SECOND


class ReproduceProblem(unittest.TestCase):
    def test_replica_never_catches_up_within_an_hour(self):
        result = naive_catch_up()
        self.assertIsNone(result.caught_up_at_seconds)

    def test_leader_sends_a_new_snapshot_every_two_minutes(self):
        self.assertEqual(naive_catch_up().snapshots_sent, 30)

    def test_transfer_one_second_longer_than_retention_loops_forever(self):
        result = catch_up(use_pin=False, transfer_seconds=RETENTION_SECONDS + 1)
        self.assertIsNone(result.caught_up_at_seconds)

    def test_transfer_within_retention_works_even_without_pins(self):
        result = catch_up(use_pin=False, transfer_seconds=RETENTION_SECONDS)
        self.assertEqual(result.snapshots_sent, 1)
        self.assertIsNotNone(result.caught_up_at_seconds)


class FixPinLogDuringCatchUp(unittest.TestCase):
    def test_replica_catches_up_after_one_snapshot(self):
        result = pinned_catch_up()
        self.assertEqual(result.snapshots_sent, 1)
        self.assertEqual(result.caught_up_at_seconds, 150)

    def test_pin_holds_back_only_the_entries_written_during_transfer(self):
        # 120 s of transfer at 2,000 writes/s = 240,000 entries kept on disk.
        self.assertEqual(pinned_catch_up().largest_log_entries, 240_000)

    def test_pin_is_released_once_the_replica_is_caught_up(self):
        log = LeaderLog()
        log.append(500_000)
        log.pins["replica-3"] = 100
        log.truncate(honour_pins=True)
        self.assertEqual(log.first_index, 101)
        del log.pins["replica-3"]
        log.truncate(honour_pins=True)
        self.assertEqual(log.first_index, 500_000 - RETAINED_ENTRIES + 1)

    def test_pin_never_lets_truncation_move_backwards(self):
        log = LeaderLog()
        log.append(500_000)
        log.truncate(honour_pins=True)
        first_before = log.first_index
        log.pins["late-replica"] = 10
        log.truncate(honour_pins=True)
        self.assertEqual(log.first_index, first_before)


class FixProtectsLeaderDisk(unittest.TestCase):
    def test_pin_over_budget_is_dropped(self):
        log = LeaderLog()
        log.pins["slow-replica"] = 0
        log.append(MAX_PINNED_ENTRIES + 1)
        log.truncate(honour_pins=True)
        self.assertNotIn("slow-replica", log.pins)
        self.assertEqual(log.dropped_pins, 1)

    def test_very_slow_transfer_fails_without_exceeding_disk_budget(self):
        result = catch_up(use_pin=True, transfer_seconds=600)
        self.assertIsNone(result.caught_up_at_seconds)
        self.assertLessEqual(result.largest_log_entries, MAX_PINNED_ENTRIES)

    def test_transfer_just_inside_budget_still_succeeds(self):
        result = catch_up(use_pin=True, transfer_seconds=500)
        self.assertEqual(result.snapshots_sent, 1)
        self.assertEqual(result.caught_up_at_seconds, 625)


if __name__ == "__main__":
    unittest.main()
