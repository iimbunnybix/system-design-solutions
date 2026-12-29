import unittest

from solution import (EXAMPLE_GROWTH_GB, EXAMPLE_SHARD_COUNT, HIGH_WATER_FRACTION,
                      SHARD_CAPACITY_GB, TenantDirectory, example_grown_sizes,
                      example_signup_sizes, full_shards, naive_placement, naive_shard_for,
                      place_all, rebalance)


def grown_directory() -> TenantDirectory:
    """Tenants placed at signup through the directory, then three of them grew."""
    directory = place_all(example_signup_sizes(), EXAMPLE_SHARD_COUNT)
    for tenant_id, size in EXAMPLE_GROWTH_GB.items():
        directory.resize_tenant(tenant_id, size)
    return directory


class ReproduceProblem(unittest.TestCase):
    def test_cluster_as_a_whole_is_far_from_full(self):
        total = sum(example_grown_sizes().values())
        self.assertAlmostEqual(total / (SHARD_CAPACITY_GB * EXAMPLE_SHARD_COUNT), 0.64, places=2)

    def test_hash_placement_overfills_two_shards(self):
        used = naive_placement(example_grown_sizes(), EXAMPLE_SHARD_COUNT)
        self.assertEqual(full_shards(used), [4, 5])
        self.assertGreater(used[5], SHARD_CAPACITY_GB)

    def test_hash_placement_leaves_other_shards_mostly_empty(self):
        used = naive_placement(example_grown_sizes(), EXAMPLE_SHARD_COUNT)
        self.assertLess(min(used), SHARD_CAPACITY_GB * 0.35)

    def test_hash_gives_a_tenant_the_same_shard_forever(self):
        self.assertEqual(naive_shard_for("tenant-120", 8), naive_shard_for("tenant-120", 8))


class FixDirectoryPlacement(unittest.TestCase):
    def test_new_tenant_goes_to_the_least_full_shard(self):
        directory = TenantDirectory(shard_count=3)
        directory.add_tenant("a", 100.0)
        directory.add_tenant("b", 50.0)
        directory.add_tenant("c", 60.0)
        self.assertEqual(directory.used_gb(), [100.0, 50.0, 60.0])
        self.assertEqual(directory.add_tenant("d", 10.0), 1)

    def test_adding_the_same_tenant_twice_is_rejected(self):
        directory = TenantDirectory(shard_count=2)
        directory.add_tenant("a", 1.0)
        with self.assertRaises(ValueError):
            directory.add_tenant("a", 1.0)

    def test_tenant_too_big_for_a_shared_shard_is_rejected(self):
        directory = TenantDirectory(shard_count=2)
        with self.assertRaises(ValueError):
            directory.add_tenant("giant", SHARD_CAPACITY_GB * HIGH_WATER_FRACTION + 1)

    def test_growth_after_signup_still_fills_shards_without_rebalancing(self):
        self.assertEqual(full_shards(grown_directory().used_gb()), [1, 5])


class FixRebalance(unittest.TestCase):
    def test_no_shard_is_above_the_high_water_mark_after_rebalancing(self):
        directory = grown_directory()
        rebalance(directory)
        limit = SHARD_CAPACITY_GB * HIGH_WATER_FRACTION
        for used in directory.used_gb():
            self.assertLessEqual(used, limit)

    def test_rebalance_moves_small_tenants_and_little_data(self):
        moves = rebalance(grown_directory())
        self.assertEqual(len(moves), 33)
        self.assertEqual(round(sum(move.size_gb for move in moves)), 185)
        self.assertLess(max(move.size_gb for move in moves), 10)

    def test_the_big_tenants_stay_where_their_data_is(self):
        moved = {move.tenant_id for move in rebalance(grown_directory())}
        for tenant_id in EXAMPLE_GROWTH_GB:
            self.assertNotIn(tenant_id, moved)

    def test_total_data_is_unchanged_by_rebalancing(self):
        directory = grown_directory()
        before = sum(directory.used_gb())
        rebalance(directory)
        self.assertAlmostEqual(sum(directory.used_gb()), before)

    def test_balanced_cluster_needs_no_moves(self):
        directory = place_all(example_signup_sizes(), EXAMPLE_SHARD_COUNT)
        self.assertEqual(rebalance(directory), [])

    def test_tenant_that_fits_nowhere_else_is_skipped_not_overfilled(self):
        directory = TenantDirectory(shard_count=2, capacity_gb=100.0)
        directory.shard_of = {"a": 0, "b": 1}
        directory.size_of = {"a": 90.0, "b": 80.0}
        self.assertEqual(rebalance(directory), [])
        self.assertEqual(directory.used_gb(), [90.0, 80.0])


if __name__ == "__main__":
    unittest.main()
