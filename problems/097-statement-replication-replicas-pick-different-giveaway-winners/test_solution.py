import random
import unittest

from solution import (CODE_TTL_SECONDS, Node, Statement, build_cluster, build_workload,
                      count_divergence, diverged_keys, execute_statement,
                      naive_statement_replication, row_based_replication, table_checksum)

SEED = 7


def replicate_workload(replicate):
    """Run the standard workload and return (primary, replicas)."""
    primary, replicas = build_cluster(SEED)
    replicate(primary, replicas, build_workload(SEED), SEED)
    return primary, replicas


class ReproduceProblem(unittest.TestCase):
    def test_replicas_store_different_giveaway_winners_than_the_primary(self):
        primary, replicas = replicate_workload(naive_statement_replication)
        wrong_winners = [key for key in diverged_keys(primary, replicas[0]) if key.endswith(":winner")]
        self.assertGreater(len(wrong_winners), 450)

    def test_replicas_store_later_code_expiry_because_they_apply_later(self):
        primary, replicas = replicate_workload(naive_statement_replication)
        key = next(k for k in diverged_keys(primary, replicas[0]) if k.endswith(":expires_at"))
        self.assertGreater(replicas[0].rows[key], primary.rows[key])

    def test_deterministic_writes_do_not_diverge(self):
        primary, replicas = replicate_workload(naive_statement_replication)
        for replica in replicas:
            status_diffs = [k for k in diverged_keys(primary, replica) if k.endswith(":status")]
            self.assertEqual(status_diffs, [])

    def test_checksums_expose_the_silent_divergence(self):
        primary, replicas = replicate_workload(naive_statement_replication)
        self.assertNotEqual(table_checksum(primary), table_checksum(replicas[0]))


class FixRowBasedReplication(unittest.TestCase):
    def test_every_replica_matches_the_primary_exactly(self):
        primary, replicas = replicate_workload(row_based_replication)
        for replica in replicas:
            self.assertEqual(diverged_keys(primary, replica), [])
            self.assertEqual(table_checksum(replica), table_checksum(primary))

    def test_divergence_counts_drop_to_zero(self):
        self.assertEqual(set(count_divergence(row_based_replication).values()), {0})
        self.assertTrue(all(count > 800 for count in count_divergence(naive_statement_replication).values()))

    def test_expiry_is_based_on_the_primary_clock(self):
        primary, replicas = replicate_workload(row_based_replication)
        # Statement index 1 is the first issue_code, executed at primary tick 1.
        self.assertEqual(replicas[0].rows["code:0:expires_at"], 1 + CODE_TTL_SECONDS)


class StatementExecution(unittest.TestCase):
    def test_unknown_operation_is_rejected(self):
        node = Node("solo", random.Random(0))
        with self.assertRaises(ValueError):
            execute_statement(node, Statement("drop_table", "x"))

    def test_execute_returns_the_values_it_wrote(self):
        node = Node("solo", random.Random(0), now_seconds=100)
        changes = execute_statement(node, Statement("issue_code", "code:a"))
        self.assertEqual(changes, {"code:a": 100 + CODE_TTL_SECONDS})
        self.assertEqual(node.rows["code:a"], 100 + CODE_TTL_SECONDS)

    def test_checksum_ignores_insertion_order(self):
        first = Node("a", random.Random(0), rows={"x": 1, "y": 2})
        second = Node("b", random.Random(0), rows={"y": 2, "x": 1})
        self.assertEqual(table_checksum(first), table_checksum(second))

    def test_missing_row_counts_as_divergence(self):
        primary = Node("p", random.Random(0), rows={"x": 1})
        replica = Node("r", random.Random(0), rows={})
        self.assertEqual(diverged_keys(primary, replica), ["x"])


if __name__ == "__main__":
    unittest.main()
