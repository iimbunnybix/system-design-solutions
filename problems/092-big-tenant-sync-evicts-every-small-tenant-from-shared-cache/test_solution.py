import unittest

from solution import (BIG_TENANT, CACHE_CAPACITY, QuotaLRUCache, SharedLRUCache,
                      all_tenant_names, read_through, small_tenant_hit_rate)


def quota_cache() -> QuotaLRUCache:
    """The fixed cache, shared by the ten tenants of the simulation."""
    return QuotaLRUCache(CACHE_CAPACITY, all_tenant_names())


def fill(cache, tenant: str, keys) -> None:
    """Read each key once through the cache."""
    for key in keys:
        read_through(cache, tenant, str(key))


class ReproduceProblem(unittest.TestCase):
    def test_small_tenants_hit_almost_always_without_the_sync(self):
        rate = small_tenant_hit_rate(SharedLRUCache(CACHE_CAPACITY), sync_running=False)
        self.assertAlmostEqual(rate, 0.99994, places=5)

    def test_sync_drops_small_tenant_hit_rate_to_56_percent(self):
        rate = small_tenant_hit_rate(SharedLRUCache(CACHE_CAPACITY), sync_running=True)
        self.assertAlmostEqual(rate, 0.5592, places=4)

    def test_one_pass_of_another_tenants_keys_evicts_a_hot_key(self):
        cache = SharedLRUCache(4)
        fill(cache, "small", ["hot"])
        fill(cache, "big", range(4))
        self.assertIsNone(cache.get("small", "hot"))


class FixTenantQuotas(unittest.TestCase):
    def test_small_tenants_keep_their_hit_rate_during_the_sync(self):
        rate = small_tenant_hit_rate(quota_cache(), sync_running=True)
        self.assertAlmostEqual(rate, 0.9959, places=4)

    def test_big_tenant_borrows_the_space_small_tenants_do_not_use(self):
        cache = quota_cache()
        small_tenant_hit_rate(cache, sync_running=True)
        self.assertEqual(cache.usage(BIG_TENANT), 2_800)
        self.assertEqual(cache.usage("tenant-1"), 800)

    def test_tenant_within_its_share_is_never_evicted_for_another(self):
        cache = QuotaLRUCache(4, ["small", "big"])      # share of 2 each
        fill(cache, "small", ["a", "b"])
        fill(cache, "big", range(100))
        self.assertEqual(cache.get("small", "a"), "row:small:a")
        self.assertEqual(cache.get("small", "b"), "row:small:b")

    def test_a_tenant_may_borrow_the_whole_cache_while_others_are_idle(self):
        cache = QuotaLRUCache(4, ["small", "big"])
        fill(cache, "big", range(4))
        self.assertEqual(cache.usage("big"), 4)

    def test_borrowed_space_is_reclaimed_when_the_owner_needs_it(self):
        cache = QuotaLRUCache(4, ["small", "big"])
        fill(cache, "big", range(4))
        fill(cache, "small", ["a", "b"])
        self.assertEqual((cache.usage("small"), cache.usage("big")), (2, 2))

    def test_tenant_over_its_share_evicts_its_own_oldest_entry(self):
        cache = QuotaLRUCache(4, ["small", "big"])
        fill(cache, "small", ["a", "b"])
        fill(cache, "big", ["1", "2", "3"])
        self.assertIsNone(cache.get("big", "1"))
        self.assertEqual(cache.get("big", "3"), "row:big:3")

    def test_recently_read_entry_survives_its_tenants_evictions(self):
        cache = QuotaLRUCache(4, ["small", "big"])
        fill(cache, "small", ["a", "b"])
        fill(cache, "big", ["1", "2"])
        cache.get("big", "1")
        fill(cache, "big", ["3"])
        self.assertEqual(cache.get("big", "1"), "row:big:1")
        self.assertIsNone(cache.get("big", "2"))


class EdgeCases(unittest.TestCase):
    def test_total_size_never_exceeds_capacity(self):
        cache = QuotaLRUCache(5, ["a", "b"])
        fill(cache, "a", range(20))
        fill(cache, "b", range(20))
        self.assertEqual(cache.usage("a") + cache.usage("b"), 5)

    def test_same_key_for_two_tenants_is_two_entries(self):
        cache = QuotaLRUCache(4, ["a", "b"])
        cache.put("a", "k", 1)
        cache.put("b", "k", 2)
        self.assertEqual((cache.get("a", "k"), cache.get("b", "k")), (1, 2))

    def test_updating_an_existing_key_does_not_evict(self):
        cache = QuotaLRUCache(2, ["a", "b"])
        cache.put("a", "k", 1)
        cache.put("b", "k", 1)
        cache.put("a", "k", 2)
        self.assertEqual((cache.get("a", "k"), cache.get("b", "k")), (2, 1))

    def test_unknown_tenant_is_rejected(self):
        with self.assertRaises(KeyError):
            quota_cache().get("stranger", "k")

    def test_capacity_smaller_than_tenant_count_is_rejected(self):
        with self.assertRaises(ValueError):
            QuotaLRUCache(1, ["a", "b"])


if __name__ == "__main__":
    unittest.main()
