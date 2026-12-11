import unittest

from solution import (FAILOVER_SECONDS, PREFERRED_HOLD_DOWN_SECONDS, always_up, bully_leader,
                      flapping_schedule, simulate, sticky_leader)

TEN_MINUTES = 600


def flapping_cluster() -> dict:
    """node-1 is preferred but drops out for 10 s every 30 s."""
    return {
        "node-1": flapping_schedule(up_seconds=20, down_seconds=10),
        "node-2": always_up,
        "node-3": always_up,
    }


class ReproduceProblem(unittest.TestCase):
    def test_leadership_moves_twice_per_flap(self):
        log = simulate(bully_leader, flapping_cluster(), TEN_MINUTES)
        self.assertEqual(log.leader_changes, 39)

    def test_writes_are_unavailable_a_third_of_the_time(self):
        log = simulate(bully_leader, flapping_cluster(), TEN_MINUTES)
        self.assertEqual(log.write_unavailable_seconds, 200)


class FixStickyLeadership(unittest.TestCase):
    def test_flapping_node_causes_only_one_failover(self):
        log = simulate(sticky_leader, flapping_cluster(), TEN_MINUTES)
        self.assertEqual(log.leader_changes, 1)
        self.assertEqual(log.leaders, ["node-1", "node-2"])

    def test_write_downtime_is_one_failover_plus_startup(self):
        log = simulate(sticky_leader, flapping_cluster(), TEN_MINUTES)
        self.assertEqual(log.write_unavailable_seconds, 2 * FAILOVER_SECONDS)

    def test_leader_failure_still_triggers_failover(self):
        self.assertEqual(sticky_leader("node-1", ["node-2", "node-3"], {}), "node-2")

    def test_returning_node_does_not_preempt_a_healthy_leader(self):
        healthy_for = {"node-1": 30, "node-2": 1000}
        self.assertEqual(sticky_leader("node-2", ["node-1", "node-2"], healthy_for), "node-2")

    def test_stable_preferred_node_gets_leadership_back(self):
        healthy_for = {"node-1": PREFERRED_HOLD_DOWN_SECONDS, "node-2": 1000}
        self.assertEqual(sticky_leader("node-2", ["node-1", "node-2"], healthy_for), "node-1")

    def test_no_live_nodes_means_no_leader(self):
        self.assertIsNone(sticky_leader("node-1", [], {}))

    def test_repaired_node_returns_as_leader_after_hold_down(self):
        repaired_at = 120
        cluster = {
            "node-1": lambda second: second < 50 or second >= repaired_at,
            "node-2": always_up,
        }
        log = simulate(sticky_leader, cluster, TEN_MINUTES)
        self.assertEqual(log.leaders, ["node-1", "node-2", "node-1"])


if __name__ == "__main__":
    unittest.main()
