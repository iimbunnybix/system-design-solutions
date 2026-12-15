import random
import unittest
from typing import Callable

from solution import (PAUSE_MS, WRITE_TIMEOUT_MS, QuorumCoordinator, Replica, SimulatedReplica,
                      WriteResult, naive_write, percentile)

WRITE_COUNT = 20_000
FAILING_DISK_SLOWDOWN = 40.0


class FixedReplica:
    """Answers every save after exactly the given time; None means no answer."""

    def __init__(self, name: str, duration_ms: float | None) -> None:
        self.name = name
        self.duration_ms = duration_ms

    def save_duration_ms(self) -> float | None:
        return self.duration_ms


def make_cluster(slowdown_of_c: float = 1.0) -> list[Replica]:
    """Servers a, b and c with their own random numbers; c can have a failing disk."""
    return [
        SimulatedReplica("a", random.Random(1)),
        SimulatedReplica("b", random.Random(2)),
        SimulatedReplica("c", random.Random(3), slowdown=slowdown_of_c),
    ]


def latencies(write: Callable[[], WriteResult]) -> list[float]:
    results = []
    for _ in range(WRITE_COUNT):
        results.append(write().latency_ms)
    return results


class ReproduceProblem(unittest.TestCase):
    def test_one_failing_disk_makes_the_typical_save_thirty_times_slower(self):
        healthy, failing = make_cluster(), make_cluster(FAILING_DISK_SLOWDOWN)
        healthy_median = percentile(latencies(lambda: naive_write(healthy)), 50)
        failing_median = percentile(latencies(lambda: naive_write(failing)), 50)
        self.assertGreater(failing_median / healthy_median, 30)

    def test_healthy_cluster_already_has_a_slow_tail(self):
        cluster = make_cluster()
        self.assertGreater(percentile(latencies(lambda: naive_write(cluster)), 99), PAUSE_MS)

    def test_one_server_down_makes_every_save_fail(self):
        cluster = [FixedReplica("a", 5), FixedReplica("b", 6), FixedReplica("c", None)]
        self.assertEqual(naive_write(cluster), WriteResult(False, WRITE_TIMEOUT_MS))


class FixQuorumWrite(unittest.TestCase):
    def test_failing_disk_no_longer_slows_down_typical_saves(self):
        coordinator = QuorumCoordinator(make_cluster(FAILING_DISK_SLOWDOWN))
        self.assertLess(percentile(latencies(lambda: coordinator.write("doc")), 50), 7)

    def test_pauses_disappear_from_the_99th_percentile_of_a_healthy_cluster(self):
        coordinator = QuorumCoordinator(make_cluster())
        self.assertLess(percentile(latencies(lambda: coordinator.write("doc")), 99), 7)

    def test_caller_waits_for_the_second_fastest_copy(self):
        cluster = [FixedReplica("a", 900), FixedReplica("b", 6), FixedReplica("c", 5)]
        self.assertEqual(QuorumCoordinator(cluster).write("doc"), WriteResult(True, 6))

    def test_save_is_confirmed_with_one_server_down(self):
        cluster = [FixedReplica("a", 5), FixedReplica("b", 6), FixedReplica("c", None)]
        self.assertEqual(QuorumCoordinator(cluster).write("doc"), WriteResult(True, 6))

    def test_save_is_not_confirmed_with_only_one_copy(self):
        cluster = [FixedReplica("a", 5), FixedReplica("b", None), FixedReplica("c", None)]
        self.assertEqual(QuorumCoordinator(cluster).write("doc"), WriteResult(False, WRITE_TIMEOUT_MS))

    def test_write_quorum_below_a_majority_is_refused(self):
        for bad_quorum in (0, 1, 4):
            with self.subTest(quorum=bad_quorum), self.assertRaises(ValueError):
                QuorumCoordinator(make_cluster(), write_quorum=bad_quorum)


class FixMissingCopiesAreRepaired(unittest.TestCase):
    def setUp(self) -> None:
        self.server_c = FixedReplica("c", None)
        cluster = [FixedReplica("a", 5), FixedReplica("b", 6), self.server_c]
        self.coordinator = QuorumCoordinator(cluster)

    def test_missed_write_is_remembered_for_the_server_that_was_down(self):
        self.coordinator.write("doc-1")
        self.assertEqual(self.coordinator.needs_repair, {"a": set(), "b": set(), "c": {"doc-1"}})

    def test_slow_copy_within_the_timeout_needs_no_repair(self):
        self.server_c.duration_ms = WRITE_TIMEOUT_MS
        self.coordinator.write("doc-1")
        self.assertEqual(self.coordinator.needs_repair["c"], set())

    def test_newer_successful_save_of_the_document_removes_the_repair_entry(self):
        self.coordinator.write("doc-1")
        self.server_c.duration_ms = 5
        self.coordinator.write("doc-1")
        self.assertEqual(self.coordinator.needs_repair["c"], set())


if __name__ == "__main__":
    unittest.main()
