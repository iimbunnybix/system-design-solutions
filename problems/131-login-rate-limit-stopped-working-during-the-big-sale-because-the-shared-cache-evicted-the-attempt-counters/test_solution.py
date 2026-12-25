import unittest

from solution import (MAX_ATTEMPTS_PER_WINDOW, WINDOW_SECONDS, CounterStore, FakeClock,
                      LoginLimiter, LruCache, NaiveLoginLimiter)

CACHE_CAPACITY = 1000
PAGES_CACHED_PER_SECOND_IN_SALE = 1500
GUESSES = 60                     # one password guess per second for a minute


def run_attack(limiter, clock: FakeClock, cache: LruCache) -> int:
    """Guess once a second while sale traffic fills the shared cache; count allowed guesses."""
    allowed = 0
    for second in range(GUESSES):
        if limiter.allow("victim"):
            allowed += 1
        for page in range(PAGES_CACHED_PER_SECOND_IN_SALE):
            cache.set(f"page:{second}:{page}", "<html>")
        clock.advance(1)
    return allowed


class ReproduceProblem(unittest.TestCase):
    def test_counter_is_evicted_by_sale_traffic(self):
        clock, cache = FakeClock(), LruCache(CACHE_CAPACITY)
        limiter = NaiveLoginLimiter(cache, clock)
        limiter.allow("victim")
        for page in range(PAGES_CACHED_PER_SECOND_IN_SALE):
            cache.set(f"page:{page}", "<html>")
        self.assertIsNone(cache.get("login:victim:0"))

    def test_attacker_gets_every_guess_during_the_sale(self):
        clock, cache = FakeClock(), LruCache(CACHE_CAPACITY)
        self.assertEqual(run_attack(NaiveLoginLimiter(cache, clock), clock, cache), GUESSES)

    def test_limit_works_when_the_cache_is_quiet(self):
        clock = FakeClock()
        limiter = NaiveLoginLimiter(LruCache(CACHE_CAPACITY), clock)
        results = [limiter.allow("victim") for _ in range(MAX_ATTEMPTS_PER_WINDOW + 1)]
        self.assertEqual(results.count(True), MAX_ATTEMPTS_PER_WINDOW)


class FixDedicatedCounterStore(unittest.TestCase):
    def test_sale_traffic_cannot_reset_the_counter(self):
        clock, cache = FakeClock(), LruCache(CACHE_CAPACITY)
        limiter = LoginLimiter(CounterStore(capacity=100, clock=clock), clock)
        self.assertEqual(run_attack(limiter, clock, cache), MAX_ATTEMPTS_PER_WINDOW)

    def test_new_window_allows_attempts_again(self):
        clock = FakeClock()
        limiter = LoginLimiter(CounterStore(capacity=100, clock=clock), clock)
        for _ in range(MAX_ATTEMPTS_PER_WINDOW):
            limiter.allow("victim")
        self.assertFalse(limiter.allow("victim"))
        clock.advance(WINDOW_SECONDS)
        self.assertTrue(limiter.allow("victim"))

    def test_expired_counters_free_space_for_new_users(self):
        clock = FakeClock()
        store = CounterStore(capacity=2, clock=clock)
        limiter = LoginLimiter(store, clock)
        limiter.allow("asha")
        limiter.allow("ravi")
        clock.advance(WINDOW_SECONDS)
        self.assertTrue(limiter.allow("maya"))
        self.assertEqual(len(store.counters), 1)

    def test_full_store_refuses_instead_of_forgetting_live_counts(self):
        clock = FakeClock()
        store = CounterStore(capacity=2, clock=clock)
        limiter = LoginLimiter(store, clock)
        limiter.allow("asha")
        limiter.allow("ravi")
        self.assertFalse(limiter.allow("maya"))
        self.assertIn("login:asha:0", store.counters)

    def test_existing_counter_keeps_counting_when_store_is_full(self):
        clock = FakeClock()
        limiter = LoginLimiter(CounterStore(capacity=1, clock=clock), clock)
        self.assertTrue(limiter.allow("asha"))
        self.assertTrue(limiter.allow("asha"))


if __name__ == "__main__":
    unittest.main()
