import unittest

from solution import (REQUESTS_PER_WINDOW, WINDOW_SECONDS, NaiveSlidingLogLimiter,
                      SlidingWindowCounterLimiter, count_allowed, steady_traffic)

HOUR = WINDOW_SECONDS
FLOOD = steady_traffic(rate_per_second=20, duration_seconds=HOUR)


class ReproduceProblem(unittest.TestCase):
    def test_one_flooding_client_stores_72000_timestamps(self):
        limiter = NaiveSlidingLogLimiter()
        count_allowed(limiter, "attacker", FLOOD)
        self.assertEqual(limiter.stored_entries(), 72_000)

    def test_client_slightly_over_the_limit_is_blocked_for_good(self):
        limiter = NaiveSlidingLogLimiter()
        three_hours_at_2000_per_hour = steady_traffic(2_000 / HOUR, 3 * HOUR)
        self.assertEqual(count_allowed(limiter, "client", three_hours_at_2000_per_hour), 1_000)

    def test_client_stays_blocked_after_the_flood_stops(self):
        limiter = NaiveSlidingLogLimiter()
        count_allowed(limiter, "attacker", FLOOD)
        calm_hour = steady_traffic(rate_per_second=0.1, duration_seconds=HOUR, start=HOUR)
        self.assertEqual(count_allowed(limiter, "attacker", calm_hour), 3)


class FixSlidingWindowCounter(unittest.TestCase):
    def test_flood_is_capped_at_the_limit(self):
        limiter = SlidingWindowCounterLimiter()
        self.assertEqual(count_allowed(limiter, "attacker", FLOOD), REQUESTS_PER_WINDOW)

    def test_memory_is_two_counters_per_key_whatever_the_traffic(self):
        limiter = SlidingWindowCounterLimiter()
        count_allowed(limiter, "attacker", FLOOD)
        count_allowed(limiter, "quiet", [10.0])
        self.assertEqual(limiter.stored_entries(), 4)

    def test_client_over_the_limit_gets_the_limit_each_hour(self):
        limiter = SlidingWindowCounterLimiter()
        three_hours_at_2000_per_hour = steady_traffic(2_000 / HOUR, 3 * HOUR)
        self.assertEqual(count_allowed(limiter, "client", three_hours_at_2000_per_hour), 3_000)

    def test_client_recovers_soon_after_the_flood_stops(self):
        limiter = SlidingWindowCounterLimiter()
        count_allowed(limiter, "attacker", FLOOD)
        calm_hour = steady_traffic(rate_per_second=0.1, duration_seconds=HOUR, start=HOUR)
        self.assertEqual(count_allowed(limiter, "attacker", calm_hour), 359)

    def test_traffic_under_the_limit_is_never_rejected(self):
        limiter = SlidingWindowCounterLimiter()
        traffic = steady_traffic(900 / HOUR, 3 * HOUR)
        self.assertEqual(count_allowed(limiter, "client", traffic), len(traffic))

    def test_burst_at_a_window_boundary_cannot_double_the_limit(self):
        limiter = SlidingWindowCounterLimiter()
        end_of_hour = steady_traffic(10, 100, start=HOUR - 100)
        start_of_next = steady_traffic(10, 100, start=HOUR)
        allowed = count_allowed(limiter, "client", end_of_hour + start_of_next)
        # A plain fixed window would allow 2,000 here; the estimate is approximate
        # because it assumes the previous window's requests were spread evenly.
        self.assertEqual(allowed, 1_028)

    def test_idle_for_two_windows_forgets_old_counts(self):
        limiter = SlidingWindowCounterLimiter()
        count_allowed(limiter, "client", FLOOD)
        self.assertTrue(limiter.allow("client", 3 * HOUR + 1))
        self.assertEqual(limiter.counts["client"].previous, 0)


if __name__ == "__main__":
    unittest.main()
