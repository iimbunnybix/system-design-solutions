import unittest

from solution import (DEFAULT_GRACE_SECONDS, NODE_DATA_GB, DelayedRecoveryPlanner,
                      NaiveRecoveryPlanner, rolling_reboot)

NODES = [f"node-{number:02d}" for number in range(1, 13)]
REBOOT_SECONDS = 240.0          # a kernel patch reboot takes 4 minutes
GAP_SECONDS = 60.0              # operators wait 1 minute between nodes


class ReproduceProblem(unittest.TestCase):
    def test_rolling_patch_moves_48_tb(self):
        copies = rolling_reboot(NaiveRecoveryPlanner(), NODES, REBOOT_SECONDS, GAP_SECONDS)
        self.assertEqual(copies.total_gb(), 48_000)

    def test_one_short_reboot_copies_the_node_twice(self):
        planner = NaiveRecoveryPlanner()
        planner.node_down("node-01", 0.0)
        planner.node_up("node-01", REBOOT_SECONDS)
        self.assertEqual(planner.copies.full_copies_gb, 2 * NODE_DATA_GB)


class FixWithGracePeriod(unittest.TestCase):
    def test_rolling_patch_only_copies_missed_writes(self):
        copies = rolling_reboot(DelayedRecoveryPlanner(), NODES, REBOOT_SECONDS, GAP_SECONDS)
        self.assertEqual(copies.full_copies_gb, 0)
        self.assertAlmostEqual(copies.catch_up_gb, 57.6)

    def test_short_reboot_catches_up_four_minutes_of_writes(self):
        planner = DelayedRecoveryPlanner()
        planner.node_down("node-01", 0.0)
        planner.node_up("node-01", REBOOT_SECONDS)
        self.assertAlmostEqual(planner.copies.catch_up_gb, 4.8)

    def test_node_that_never_returns_is_re_replicated_after_the_grace_period(self):
        planner = DelayedRecoveryPlanner()
        planner.node_down("node-01", 0.0)
        planner.tick(DEFAULT_GRACE_SECONDS - 1)
        self.assertEqual(planner.copies.full_copies_gb, 0)
        planner.tick(DEFAULT_GRACE_SECONDS)
        self.assertEqual(planner.copies.full_copies_gb, NODE_DATA_GB)

    def test_lost_node_is_copied_only_once_however_often_tick_runs(self):
        planner = DelayedRecoveryPlanner()
        planner.node_down("node-01", 0.0)
        for second in range(600, 700):
            planner.tick(float(second))
        self.assertEqual(planner.copies.full_copies_gb, NODE_DATA_GB)

    def test_node_returning_after_being_given_up_rejoins_empty(self):
        planner = DelayedRecoveryPlanner()
        planner.node_down("node-01", 0.0)
        planner.node_up("node-01", DEFAULT_GRACE_SECONDS + 60)
        self.assertEqual(planner.copies.full_copies_gb, 2 * NODE_DATA_GB)
        self.assertEqual(planner.copies.catch_up_gb, 0)

    def test_cluster_is_degraded_only_during_the_wait(self):
        planner = DelayedRecoveryPlanner()
        planner.node_down("node-01", 0.0)
        self.assertTrue(planner.is_degraded())
        planner.tick(DEFAULT_GRACE_SECONDS)
        self.assertFalse(planner.is_degraded())

    def test_second_failure_skips_the_wait_to_protect_the_last_copy(self):
        planner = DelayedRecoveryPlanner()
        planner.node_down("node-01", 0.0)
        planner.node_down("node-02", 30.0)
        self.assertEqual(planner.copies.full_copies_gb, 2 * NODE_DATA_GB)
        self.assertFalse(planner.is_degraded())

    def test_zero_grace_behaves_like_immediate_re_replication(self):
        planner = DelayedRecoveryPlanner(grace_seconds=0.0)
        planner.node_down("node-01", 0.0)
        planner.tick(0.0)
        self.assertEqual(planner.copies.full_copies_gb, NODE_DATA_GB)


if __name__ == "__main__":
    unittest.main()
