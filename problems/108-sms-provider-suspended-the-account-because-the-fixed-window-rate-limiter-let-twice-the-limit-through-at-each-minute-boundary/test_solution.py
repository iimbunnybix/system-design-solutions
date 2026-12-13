import unittest

from solution import (LIMIT_PER_WINDOW, FixedWindowLimiter, SubWindowLimiter, boundary_burst,
                      bursty_day, max_in_any_rolling_window, send_burst)

SEED = 108


class ReproduceProblem(unittest.TestCase):
    def test_boundary_burst_admits_twice_the_limit_in_two_seconds(self):
        admitted = send_burst(FixedWindowLimiter(), boundary_burst())
        self.assertEqual(len(admitted), 2 * LIMIT_PER_WINDOW)
        self.assertEqual(max_in_any_rolling_window(admitted), 2 * LIMIT_PER_WINDOW)

    def test_bursty_traffic_exceeds_the_provider_limit(self):
        admitted = send_burst(FixedWindowLimiter(), bursty_day(SEED))
        self.assertEqual(max_in_any_rolling_window(admitted), 2 * LIMIT_PER_WINDOW)


class FixSubWindowCounters(unittest.TestCase):
    def test_boundary_burst_admits_only_the_limit(self):
        admitted = send_burst(SubWindowLimiter(), boundary_burst())
        self.assertEqual(max_in_any_rolling_window(admitted), LIMIT_PER_WINDOW)

    def test_bursty_traffic_never_exceeds_the_limit_in_any_rolling_minute(self):
        admitted = send_burst(SubWindowLimiter(), bursty_day(SEED))
        self.assertLessEqual(max_in_any_rolling_window(admitted), LIMIT_PER_WINDOW)

    def test_bursty_day_throughput_cost(self):
        traffic = bursty_day(SEED)
        self.assertEqual(len(send_burst(FixedWindowLimiter(), traffic)), 137_067)
        self.assertEqual(len(send_burst(SubWindowLimiter(), traffic)), 119_732)

    def test_capacity_returns_once_old_sub_windows_age_out(self):
        limiter = SubWindowLimiter()
        send_burst(limiter, [5.0] * LIMIT_PER_WINDOW)
        self.assertFalse(limiter.allow("sms-provider", 65.0))
        self.assertTrue(limiter.allow("sms-provider", 70.0))

    def test_keys_are_limited_independently(self):
        limiter = SubWindowLimiter()
        send_burst(limiter, [1.0] * LIMIT_PER_WINDOW)
        self.assertTrue(limiter.allow("other-provider", 1.0))

    def test_window_must_divide_into_sub_windows(self):
        with self.assertRaises(ValueError):
            SubWindowLimiter(window_seconds=60, sub_window_seconds=7)


class RollingWindowCounter(unittest.TestCase):
    def test_requests_exactly_one_window_apart_are_in_different_windows(self):
        self.assertEqual(max_in_any_rolling_window([0.0, 60.0]), 1)

    def test_requests_inside_one_window_are_counted_together(self):
        self.assertEqual(max_in_any_rolling_window([0.0, 30.0, 59.9]), 3)


if __name__ == "__main__":
    unittest.main()
