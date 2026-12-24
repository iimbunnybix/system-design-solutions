import random
import unittest

from solution import (APP_CACHE_TTL_SECONDS, AgeAwareCacheLayer, NaiveCacheLayer,
                      PriceDatabase, Traffic, longest_stale_view)

OLD_PRICE = 100
NEW_PRICE = 90
PRICE_CHANGE_AT = 1
RANDOM_TRIALS = 300


def worst_case_traffic() -> Traffic:
    """App cache filled at 0; a CDN miss just before the app entry expires; the
    shopper first opens the page just before the CDN entry expires."""
    return Traffic(app_requests=[0], cdn_requests=[599],
                   shopper_requests=list(range(898, 1_500)))


def random_traffic(rng: random.Random) -> Traffic:
    shopper_start = rng.randrange(0, 1_100)
    return Traffic(app_requests=sorted(rng.sample(range(700), 2)),
                   cdn_requests=sorted(rng.sample(range(1_100), 3)),
                   shopper_requests=list(range(shopper_start, 1_700)))


def worst_over_random_traffic(age_aware: bool) -> int:
    rng = random.Random(7)
    worst = 0
    for _ in range(RANDOM_TRIALS):
        traffic = random_traffic(rng)
        change_at = rng.randrange(0, 300)
        worst = max(worst, longest_stale_view(traffic, change_at, age_aware))
    return worst


class ReproduceProblem(unittest.TestCase):
    def test_old_price_is_shown_956_seconds_after_the_change(self):
        stale = longest_stale_view(worst_case_traffic(), PRICE_CHANGE_AT, age_aware=False)
        self.assertEqual(stale, 956)

    def test_staleness_exceeds_the_longest_single_ttl(self):
        self.assertGreater(worst_over_random_traffic(age_aware=False), APP_CACHE_TTL_SECONDS)

    def test_naive_layer_restarts_the_ttl_on_an_old_value(self):
        database = PriceDatabase(OLD_PRICE)
        app_cache = NaiveCacheLayer(600, database)
        cdn = NaiveCacheLayer(300, app_cache)
        app_cache.get(0)
        cdn.get(599)
        database.price = NEW_PRICE
        self.assertEqual(cdn.get(898).price, OLD_PRICE)


class FixPropagatesOriginTime(unittest.TestCase):
    def test_worst_case_traffic_never_sees_the_old_price(self):
        stale = longest_stale_view(worst_case_traffic(), PRICE_CHANGE_AT, age_aware=True)
        self.assertEqual(stale, 0)

    def test_staleness_stays_below_the_longest_ttl(self):
        self.assertLess(worst_over_random_traffic(age_aware=True), APP_CACHE_TTL_SECONDS)

    def test_value_is_kept_only_for_its_remaining_lifetime(self):
        database = PriceDatabase(OLD_PRICE)
        app_cache = AgeAwareCacheLayer(600, database)
        cdn = AgeAwareCacheLayer(300, app_cache)
        app_cache.get(0)
        cdn.get(100)              # value is 100 s old: CDN keeps it until 300, not 400
        database.price = NEW_PRICE
        self.assertEqual(cdn.get(299).price, OLD_PRICE)
        self.assertEqual(app_cache.get(300).price, OLD_PRICE)   # app keeps it until 600
        self.assertEqual(cdn.get(300).price, OLD_PRICE)         # passed on, not stored
        self.assertIsNone(cdn.entry)


class FixEdgeCases(unittest.TestCase):
    def test_value_already_older_than_the_ttl_is_returned_but_not_stored(self):
        database = PriceDatabase(OLD_PRICE)
        app_cache = AgeAwareCacheLayer(600, database)
        browser = AgeAwareCacheLayer(60, app_cache)
        app_cache.get(0)
        self.assertEqual(browser.get(500).price, OLD_PRICE)
        self.assertIsNone(browser.entry)

    def test_outer_layer_with_a_longer_ttl_keeps_its_own_limit(self):
        database = PriceDatabase(OLD_PRICE)
        app_cache = AgeAwareCacheLayer(60, database)
        cdn = AgeAwareCacheLayer(300, app_cache)
        cdn.get(0)
        database.price = NEW_PRICE
        self.assertEqual(cdn.get(299).price, OLD_PRICE)
        self.assertEqual(cdn.get(300).price, NEW_PRICE)

    def test_fresh_value_from_the_database_is_stored(self):
        browser = AgeAwareCacheLayer(60, PriceDatabase(OLD_PRICE))
        browser.get(10)
        self.assertEqual(browser.entry.origin_time, 10)


if __name__ == "__main__":
    unittest.main()
