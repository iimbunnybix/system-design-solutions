import unittest

from solution import (WRITE_DEADLINE_MS, Ack, copies_left_after_failure, naive_wait_for_quorum,
                      simulate_acks, wait_for_quorum)

WRITE_ID = "w-1001"
# r1 answers slowly (150 ms > the 100 ms retry interval); r2 and r3 are cut off.
SLOW_R1_ONLY = {"r1": 150, "r2": None, "r3": None}
HEALTHY = {"r1": 20, "r2": 30, "r3": 40}


class ReproduceProblem(unittest.TestCase):
    def test_write_is_reported_saved_with_only_one_replica(self):
        result = naive_wait_for_quorum(WRITE_ID, simulate_acks(WRITE_ID, SLOW_R1_ONLY))
        self.assertTrue(result.success)
        self.assertEqual(result.acked_by, {"r1"})

    def test_success_comes_from_r1s_second_ack(self):
        result = naive_wait_for_quorum(WRITE_ID, simulate_acks(WRITE_ID, SLOW_R1_ONLY))
        self.assertEqual(result.decided_at_ms, 250)  # retry sent at 100 ms + 150 ms

    def test_losing_r1_loses_the_acknowledged_write(self):
        result = naive_wait_for_quorum(WRITE_ID, simulate_acks(WRITE_ID, SLOW_R1_ONLY))
        self.assertEqual(copies_left_after_failure(result, "r1"), 0)


class FixDistinctReplicas(unittest.TestCase):
    def test_one_replica_acking_many_times_is_not_a_quorum(self):
        result = wait_for_quorum(WRITE_ID, simulate_acks(WRITE_ID, SLOW_R1_ONLY))
        self.assertFalse(result.success)
        self.assertEqual(result.decided_at_ms, WRITE_DEADLINE_MS)

    def test_healthy_cluster_succeeds_on_the_second_distinct_replica(self):
        result = wait_for_quorum(WRITE_ID, simulate_acks(WRITE_ID, HEALTHY))
        self.assertTrue(result.success)
        self.assertEqual(result.acked_by, {"r1", "r2"})
        self.assertEqual(result.decided_at_ms, 30)

    def test_successful_write_survives_losing_any_one_replica(self):
        result = wait_for_quorum(WRITE_ID, simulate_acks(WRITE_ID, HEALTHY))
        for replica in ("r1", "r2", "r3"):
            self.assertGreaterEqual(copies_left_after_failure(result, replica), 1)

    def test_two_slow_replicas_still_reach_quorum(self):
        latencies = {"r1": 150, "r2": 180, "r3": None}
        result = wait_for_quorum(WRITE_ID, simulate_acks(WRITE_ID, latencies))
        self.assertTrue(result.success)
        self.assertEqual(result.decided_at_ms, 180)

    def test_late_ack_for_an_earlier_write_is_ignored(self):
        acks = [Ack(10, "r2", "w-1000"), Ack(20, "r1", WRITE_ID)]
        self.assertFalse(wait_for_quorum(WRITE_ID, acks).success)

    def test_ack_from_an_unknown_node_is_ignored(self):
        acks = [Ack(10, "r9", WRITE_ID), Ack(20, "r1", WRITE_ID)]
        self.assertFalse(wait_for_quorum(WRITE_ID, acks).success)

    def test_acks_after_the_deadline_do_not_count(self):
        acks = [Ack(10, "r1", WRITE_ID), Ack(WRITE_DEADLINE_MS + 1, "r2", WRITE_ID)]
        self.assertFalse(wait_for_quorum(WRITE_ID, acks).success)


if __name__ == "__main__":
    unittest.main()
