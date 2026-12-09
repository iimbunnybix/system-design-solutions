import unittest

from solution import (Replica, Write, anti_entropy, diverged_keys, fixed_is_newer,
                      naive_is_newer, simulate)

SAME_MS = 1_700_000_000_000
KEY_COUNT = 10_000
WINDOW_MS = 20
SEED = 7


def concurrent_writes_on_two_replicas(is_newer) -> list[Replica]:
    """'eu' and 'us' each accept a write to the same key in the same ms."""
    eu = Replica("eu", is_newer)
    us = Replica("us", is_newer)
    from_eu = eu.write_locally("user:42:email", "a@example.com", SAME_MS)
    from_us = us.write_locally("user:42:email", "b@example.com", SAME_MS)
    us.apply(from_eu)
    eu.apply(from_us)
    return [eu, us]


class ReproduceProblem(unittest.TestCase):
    def test_same_millisecond_writes_leave_replicas_disagreeing(self):
        eu, us = concurrent_writes_on_two_replicas(naive_is_newer)
        self.assertEqual(eu.value_of("user:42:email"), "a@example.com")
        self.assertEqual(us.value_of("user:42:email"), "b@example.com")

    def test_anti_entropy_never_repairs_the_divergence(self):
        replicas = concurrent_writes_on_two_replicas(naive_is_newer)
        anti_entropy(replicas)
        anti_entropy(replicas)
        self.assertEqual(diverged_keys(replicas), ["user:42:email"])

    def test_about_five_percent_of_keys_diverge_in_a_20ms_window(self):
        diverged = simulate(naive_is_newer, KEY_COUNT, WINDOW_MS, SEED)
        self.assertEqual(len(diverged), 518)


class FixWithTotalOrderVersions(unittest.TestCase):
    def test_same_millisecond_writes_converge_to_one_value(self):
        replicas = concurrent_writes_on_two_replicas(fixed_is_newer)
        self.assertEqual(diverged_keys(replicas), [])

    def test_winner_is_the_same_whatever_the_delivery_order(self):
        first = Write("k", "x", SAME_MS, "eu", 1)
        second = Write("k", "y", SAME_MS, "us", 1)
        one = Replica("one", fixed_is_newer)
        other = Replica("other", fixed_is_newer)
        one.apply(first)
        one.apply(second)
        other.apply(second)
        other.apply(first)
        self.assertEqual(one.value_of("k"), other.value_of("k"))

    def test_strictly_newer_timestamp_still_wins(self):
        replica = Replica("r", fixed_is_newer)
        replica.apply(Write("k", "new", SAME_MS + 1, "aa", 1))
        replica.apply(Write("k", "old", SAME_MS, "zz", 9))
        self.assertEqual(replica.value_of("k"), "new")

    def test_two_writes_on_one_node_in_one_ms_keep_the_later_one(self):
        replica = Replica("eu", fixed_is_newer)
        replica.write_locally("k", "first", SAME_MS)
        replica.write_locally("k", "second", SAME_MS)
        self.assertEqual(replica.value_of("k"), "second")

    def test_reapplying_the_same_write_changes_nothing(self):
        replica = Replica("r", fixed_is_newer)
        write = Write("k", "v", SAME_MS, "eu", 1)
        replica.apply(write)
        replica.apply(write)
        self.assertEqual(replica.data["k"], write)

    def test_no_keys_diverge_in_the_simulation(self):
        self.assertEqual(simulate(fixed_is_newer, KEY_COUNT, WINDOW_MS, SEED), [])


if __name__ == "__main__":
    unittest.main()
