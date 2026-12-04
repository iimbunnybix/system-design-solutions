import unittest

from solution import (BOUNDED_POLICY, GIB, MIB, NAIVE_POLICY, HintPolicy,
                      keys_missing_on, new_cluster, repair, replicas_for,
                      run_outage)

WRITES_PER_MINUTE = 500
VALUE_BYTES = 64 * 1024
FREE_DISK_BYTES = int(1.5 * GIB)
LONG_OUTAGE_MINUTES = 6 * 60
SHORT_OUTAGE_MINUTES = 20
DEAD_NODE = 0


def outage(policy: HintPolicy, minutes: int):
    """Node 0 is down while 500 writes of 64 KiB arrive every minute."""
    return run_outage(policy, minutes, WRITES_PER_MINUTE, FREE_DISK_BYTES, VALUE_BYTES)


class ReproduceProblem(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cluster = outage(NAIVE_POLICY, LONG_OUTAGE_MINUTES)

    def test_two_healthy_nodes_crash_with_full_disks_after_about_four_hours(self):
        self.assertEqual(self.cluster.crashed_by_hints, [(1, 244), (3, 245)])

    def test_writes_start_failing_once_healthy_nodes_crash(self):
        self.assertEqual(self.cluster.failed_writes, 45_811)

    def test_returning_node_is_silently_missing_data_with_no_repair_scheduled(self):
        self.cluster.recover(DEAD_NODE)
        self.assertEqual(keys_missing_on(self.cluster, DEAD_NODE), 49_154)
        self.assertEqual(self.cluster.needs_repair, set())

    def test_four_hour_outage_does_not_yet_crash_anything(self):
        cluster = outage(NAIVE_POLICY, 240)
        self.assertEqual(cluster.crashed_by_hints, [])


class FixBoundedHints(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cluster = outage(BOUNDED_POLICY, LONG_OUTAGE_MINUTES)

    def test_no_node_crashes_and_no_write_fails(self):
        self.assertEqual(self.cluster.crashed_by_hints, [])
        self.assertEqual(self.cluster.failed_writes, 0)

    def test_hint_storage_stays_far_below_free_disk(self):
        for node in self.cluster.nodes:
            self.assertLess(node.hint_bytes, 400 * MIB)

    def test_hints_after_the_window_are_dropped_and_the_node_is_marked_for_repair(self):
        self.assertEqual(self.cluster.hints_dropped, 89_925)
        self.assertEqual(self.cluster.needs_repair, {DEAD_NODE})

    def test_repair_after_recovery_restores_every_missing_key(self):
        cluster = outage(BOUNDED_POLICY, LONG_OUTAGE_MINUTES)
        cluster.recover(DEAD_NODE)
        self.assertEqual(repair(cluster, DEAD_NODE), 89_925)
        self.assertEqual(keys_missing_on(cluster, DEAD_NODE), 0)
        self.assertEqual(cluster.needs_repair, set())


class FixShortOutage(unittest.TestCase):
    def test_short_outage_is_fully_healed_by_hint_replay(self):
        cluster = outage(BOUNDED_POLICY, SHORT_OUTAGE_MINUTES)
        replayed = cluster.recover(DEAD_NODE)
        self.assertEqual(replayed, 6_099)
        self.assertEqual(keys_missing_on(cluster, DEAD_NODE), 0)
        self.assertEqual(cluster.needs_repair, set())

    def test_replayed_hints_free_the_hint_storage(self):
        cluster = outage(BOUNDED_POLICY, SHORT_OUTAGE_MINUTES)
        cluster.recover(DEAD_NODE)
        for node in cluster.nodes:
            self.assertEqual(node.hint_bytes, 0)
            self.assertEqual(node.hints, [])


class FixHintBudget(unittest.TestCase):
    def test_space_budget_caps_hints_even_without_a_time_window(self):
        policy = HintPolicy(max_hint_window_minutes=None, hint_budget_bytes=256 * MIB)
        cluster = outage(policy, LONG_OUTAGE_MINUTES)
        self.assertEqual(cluster.crashed_by_hints, [])
        for node in cluster.nodes:
            self.assertLessEqual(node.hint_bytes, 256 * MIB)
        self.assertEqual(cluster.needs_repair, {DEAD_NODE})


class QuorumAndPlacement(unittest.TestCase):
    def test_each_key_has_three_distinct_replicas(self):
        self.assertEqual(len(set(replicas_for("doc-1"))), 3)

    def test_write_fails_when_two_of_three_replicas_are_down(self):
        cluster = new_cluster(BOUNDED_POLICY, FREE_DISK_BYTES, VALUE_BYTES)
        replicas = replicas_for("doc-x")
        cluster.take_down(replicas[0], minute=0)
        cluster.take_down(replicas[1], minute=0)
        self.assertFalse(cluster.write("doc-x", minute=0))
        self.assertEqual(cluster.failed_writes, 1)

    def test_hint_does_not_count_towards_the_write_quorum(self):
        cluster = new_cluster(BOUNDED_POLICY, FREE_DISK_BYTES, VALUE_BYTES)
        replicas = replicas_for("doc-x")
        cluster.take_down(replicas[0], minute=0)
        self.assertTrue(cluster.write("doc-x", minute=0))
        hints = [hint for node in cluster.nodes for hint in node.hints]
        self.assertEqual(len(hints), 1)
        self.assertEqual(hints[0].target, replicas[0])


if __name__ == "__main__":
    unittest.main()
