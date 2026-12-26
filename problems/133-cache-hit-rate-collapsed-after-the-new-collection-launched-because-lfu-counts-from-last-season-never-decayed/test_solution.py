import unittest

from solution import AgingLfuCache, NaiveLfuCache

CAPACITY = 50
OLD_SEASON_PRODUCTS = [f"old-{number}" for number in range(CAPACITY)]
NEW_COLLECTION = [f"new-{number}" for number in range(40)]
OLD_SEASON_ROUNDS = 400
LAUNCH_ROUNDS = 250


def run_old_season(cache: NaiveLfuCache) -> None:
    """Last season: 50 products viewed 400 times each (20,000 requests)."""
    for _ in range(OLD_SEASON_ROUNDS):
        for product in OLD_SEASON_PRODUCTS:
            cache.access(product)


def run_launch(cache: NaiveLfuCache) -> float:
    """New collection: 40 products viewed in turn, 10,000 requests; return the hit rate."""
    cache.reset_stats()
    for _ in range(LAUNCH_ROUNDS):
        for product in NEW_COLLECTION:
            cache.access(product)
    return cache.hit_rate()


class ReproduceProblem(unittest.TestCase):
    def test_new_collection_almost_never_hits_the_cache(self):
        cache = NaiveLfuCache(CAPACITY)
        run_old_season(cache)
        self.assertEqual(run_launch(cache), 0.0)

    def test_cache_is_still_full_of_last_season(self):
        cache = NaiveLfuCache(CAPACITY)
        run_old_season(cache)
        run_launch(cache)
        old_entries = [key for key in cache.counts if key.startswith("old-")]
        self.assertEqual(len(old_entries), 49)

    def test_same_traffic_on_an_empty_cache_hits_almost_always(self):
        # Proves the cache is big enough: the stale counts are the only problem.
        self.assertGreater(run_launch(NaiveLfuCache(CAPACITY)), 0.99)


class FixAgesFrequencyCounts(unittest.TestCase):
    def test_new_collection_gets_a_high_hit_rate(self):
        cache = AgingLfuCache(CAPACITY)
        run_old_season(cache)
        self.assertAlmostEqual(run_launch(cache), 0.846, places=3)

    def test_stale_entries_decay_and_are_evicted(self):
        cache = AgingLfuCache(CAPACITY)
        run_old_season(cache)
        run_launch(cache)
        self.assertEqual(sum(key.startswith("new-") for key in cache.counts), 40)

    def test_aging_halves_every_count(self):
        cache = AgingLfuCache(capacity=2, accesses_per_slot=100)
        cache.counts = {"a": 9, "b": 1}
        cache.age_counts()
        self.assertEqual(cache.counts, {"a": 4, "b": 0})

    def test_aging_happens_once_per_period(self):
        cache = AgingLfuCache(capacity=1, accesses_per_slot=4)
        for _ in range(4):
            cache.access("a")
        # 4 accesses then one halving: 4 // 2 == 2.
        self.assertEqual(cache.counts["a"], 2)

    def test_popular_item_still_beats_a_one_off_request(self):
        cache = AgingLfuCache(capacity=2, accesses_per_slot=1000)
        for _ in range(5):
            cache.access("popular")
        cache.access("one-off")
        cache.access("another-one-off")
        self.assertIn("popular", cache.counts)
        self.assertNotIn("one-off", cache.counts)

    def test_capacity_must_be_positive(self):
        with self.assertRaises(ValueError):
            AgingLfuCache(0)


if __name__ == "__main__":
    unittest.main()
