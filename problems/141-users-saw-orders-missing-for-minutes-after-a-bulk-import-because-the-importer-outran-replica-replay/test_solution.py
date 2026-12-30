import unittest

from solution import (BATCH_ROWS, MAX_LAG_SECONDS, Replica, lag_aware_batches, naive_batches,
                      run_import)

IMPORT_ROWS = 1_000_000
STEADY_USER_TRAFFIC = [1_000]                 # rows per second from customers
TRAFFIC_RISES_AFTER_A_MINUTE = [1_000] * 60 + [3_000]


class ReproduceProblem(unittest.TestCase):
    def setUp(self):
        self.report = run_import(IMPORT_ROWS, STEADY_USER_TRAFFIC, lag_aware=False)

    def test_import_finishes_in_50_seconds(self):
        self.assertEqual(self.report.seconds_taken, 50)

    def test_replica_falls_161_seconds_behind(self):
        self.assertEqual(self.report.max_lag_seconds, 161.0)

    def test_every_second_of_the_import_breaks_the_lag_target(self):
        self.assertEqual(self.report.seconds_over_lag_target, 50)

    def test_lag_keeps_growing_while_the_import_runs(self):
        lags = self.report.lag_by_second
        self.assertTrue(all(earlier < later for earlier, later in zip(lags, lags[1:])))


class FixLagAwareImporter(unittest.TestCase):
    def test_replica_never_exceeds_the_lag_target(self):
        report = run_import(IMPORT_ROWS, STEADY_USER_TRAFFIC, lag_aware=True)
        self.assertLessEqual(report.max_lag_seconds, MAX_LAG_SECONDS)
        self.assertEqual(report.seconds_over_lag_target, 0)

    def test_import_uses_only_spare_replay_capacity(self):
        # 5,000 rows/s replay - 1,000 rows/s live traffic = 4,000 rows/s for the import.
        report = run_import(IMPORT_ROWS, STEADY_USER_TRAFFIC, lag_aware=True)
        self.assertEqual(report.seconds_taken, 250)

    def test_importer_slows_down_when_live_traffic_rises(self):
        report = run_import(IMPORT_ROWS, TRAFFIC_RISES_AFTER_A_MINUTE, lag_aware=True)
        self.assertEqual(report.seconds_taken, 440)
        self.assertEqual(report.seconds_over_lag_target, 0)

    def test_no_batch_is_sent_while_the_replica_is_already_behind(self):
        replica = Replica(backlog_rows=6_000)
        self.assertEqual(lag_aware_batches(replica, IMPORT_ROWS), 0)

    def test_last_partial_batch_is_still_sent(self):
        report = run_import(BATCH_ROWS + 1, STEADY_USER_TRAFFIC, lag_aware=True)
        self.assertEqual(report.seconds_taken, 1)

    def test_import_that_can_never_run_fails_loudly(self):
        with self.assertRaises(RuntimeError):
            run_import(IMPORT_ROWS, [6_000], lag_aware=True)


class BatchCounting(unittest.TestCase):
    def test_naive_importer_sends_twenty_batches_a_second(self):
        self.assertEqual(naive_batches(Replica(), IMPORT_ROWS), 20)

    def test_naive_importer_rounds_up_the_final_batch(self):
        self.assertEqual(naive_batches(Replica(), 1_500), 2)

    def test_empty_replica_accepts_five_batches_within_one_second_of_lag(self):
        self.assertEqual(lag_aware_batches(Replica(), IMPORT_ROWS), 5)


if __name__ == "__main__":
    unittest.main()
