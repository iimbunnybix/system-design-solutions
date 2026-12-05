import unittest

from solution import (connection_counts, deterministic_subset, make_backends,
                      naive_random_subset)

API_SERVERS = 300
STORAGE_BACKENDS = 100
SUBSET_SIZE = 10


def fleet_load(deterministic: bool, backends: int = STORAGE_BACKENDS,
               clients: int = API_SERVERS):
    """Connections per backend for the whole fleet."""
    return connection_counts(make_backends(backends), clients, SUBSET_SIZE, deterministic)


class ReproduceProblem(unittest.TestCase):
    def test_random_subsets_put_44_connections_on_the_busiest_backend(self):
        self.assertEqual(fleet_load(deterministic=False).busiest(), 44)

    def test_random_subsets_leave_the_quietest_backend_with_17(self):
        self.assertEqual(fleet_load(deterministic=False).quietest(), 17)

    def test_busiest_backend_runs_about_one_and_a_half_times_the_average(self):
        self.assertAlmostEqual(fleet_load(deterministic=False).peak_to_average(), 1.47, places=2)

    def test_random_subset_is_still_a_valid_subset(self):
        subset = naive_random_subset(make_backends(STORAGE_BACKENDS), 7, SUBSET_SIZE)
        self.assertEqual(len(set(subset)), SUBSET_SIZE)


class FixDeterministicSubsetting(unittest.TestCase):
    def test_every_backend_gets_exactly_the_average(self):
        report = fleet_load(deterministic=True)
        self.assertEqual((report.busiest(), report.quietest()), (30, 30))

    def test_clients_in_one_round_never_share_a_backend(self):
        backends = make_backends(STORAGE_BACKENDS)
        seen: set[str] = set()
        for client_id in range(STORAGE_BACKENDS // SUBSET_SIZE):
            subset = deterministic_subset(backends, client_id, SUBSET_SIZE)
            self.assertFalse(seen & set(subset))
            seen.update(subset)
        self.assertEqual(seen, set(backends))

    def test_subset_is_stable_for_the_same_client(self):
        backends = make_backends(STORAGE_BACKENDS)
        first = deterministic_subset(backends, 42, SUBSET_SIZE)
        self.assertEqual(deterministic_subset(backends, 42, SUBSET_SIZE), first)

    def test_backend_list_order_does_not_change_the_subset(self):
        backends = make_backends(STORAGE_BACKENDS)
        reversed_backends = list(reversed(backends))
        self.assertEqual(deterministic_subset(backends, 5, SUBSET_SIZE),
                         deterministic_subset(reversed_backends, 5, SUBSET_SIZE))

    def test_caller_list_is_not_shuffled_in_place(self):
        backends = make_backends(STORAGE_BACKENDS)
        original = list(backends)
        deterministic_subset(backends, 3, SUBSET_SIZE)
        self.assertEqual(backends, original)


class EdgeCases(unittest.TestCase):
    def test_backends_not_a_multiple_of_subset_size_stay_nearly_even(self):
        report = fleet_load(deterministic=True, backends=103)
        self.assertEqual((report.busiest(), report.quietest()), (30, 27))

    def test_unfinished_last_round_differs_by_at_most_one(self):
        report = fleet_load(deterministic=True, clients=305)
        self.assertLessEqual(report.busiest() - report.quietest(), 1)

    def test_subset_as_large_as_the_fleet_uses_every_backend(self):
        backends = make_backends(5)
        self.assertEqual(sorted(deterministic_subset(backends, 9, 5)), backends)

    def test_subset_larger_than_the_fleet_is_rejected(self):
        with self.assertRaises(ValueError):
            deterministic_subset(make_backends(5), 0, 6)

    def test_zero_subset_size_is_rejected(self):
        with self.assertRaises(ValueError):
            deterministic_subset(make_backends(5), 0, 0)


if __name__ == "__main__":
    unittest.main()
