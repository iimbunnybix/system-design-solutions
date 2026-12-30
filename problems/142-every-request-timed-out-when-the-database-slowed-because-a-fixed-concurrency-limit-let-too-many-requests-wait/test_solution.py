import unittest

from solution import (BASE_LATENCY_SECONDS, CLIENT_TIMEOUT_SECONDS, MAX_LIMIT, MIN_LIMIT,
                      TARGET_LATENCY_SECONDS, next_limit_aimd, run, serve_one_second)

ARRIVALS = 1_500                     # requests per second
HEALTHY, DEGRADED = 2_000, 500       # database queries per second
TIMELINE = [HEALTHY] * 60 + [DEGRADED] * 120 + [HEALTHY] * 60
DEGRADED_START, DEGRADED_END = 60, 180


class ReproduceProblem(unittest.TestCase):
    def setUp(self):
        self.report = run(ARRIVALS, TIMELINE, adaptive=False)

    def test_healthy_database_serves_everyone(self):
        self.assertEqual(self.report.succeeded_between(0, DEGRADED_START), 60 * ARRIVALS)

    def test_slow_database_makes_every_request_wait_point_four_seconds(self):
        self.assertAlmostEqual(self.report.seconds[DEGRADED_START].latency, 0.4)

    def test_nothing_succeeds_for_two_minutes_although_the_server_stays_busy(self):
        self.assertEqual(self.report.succeeded_between(DEGRADED_START, DEGRADED_END), 0)
        self.assertEqual(self.report.completed_between(DEGRADED_START, DEGRADED_END), 60_000)


class FixAdaptiveLimit(unittest.TestCase):
    def setUp(self):
        self.report = run(ARRIVALS, TIMELINE, adaptive=True)

    def test_most_of_the_slow_databases_capacity_becomes_successful_requests(self):
        self.assertEqual(self.report.succeeded_between(DEGRADED_START, DEGRADED_END), 58_500)

    def test_limit_converges_within_three_seconds(self):
        seconds = self.report.seconds[DEGRADED_START:DEGRADED_END]
        failing = [index for index, second in enumerate(seconds) if second.succeeded == 0]
        self.assertEqual(failing, [0, 1, 2])

    def test_latency_stays_under_the_client_timeout_once_converged(self):
        for second in self.report.seconds[DEGRADED_START + 3:DEGRADED_END]:
            self.assertLessEqual(second.latency, CLIENT_TIMEOUT_SECONDS)

    def test_excess_requests_are_rejected_fast_instead_of_timing_out(self):
        second = self.report.seconds[DEGRADED_START + 10]
        self.assertEqual(second.rejected, ARRIVALS - DEGRADED)

    def test_full_traffic_is_served_again_after_recovery(self):
        self.assertEqual(self.report.succeeded_between(DEGRADED_END, len(TIMELINE)), 60 * ARRIVALS)


class AimdRules(unittest.TestCase):
    def test_slow_second_halves_the_limit(self):
        self.assertEqual(next_limit_aimd(200, TARGET_LATENCY_SECONDS + 0.01), 100)

    def test_fast_second_adds_ten(self):
        self.assertEqual(next_limit_aimd(200, TARGET_LATENCY_SECONDS), 210)

    def test_limit_never_drops_below_the_minimum(self):
        self.assertEqual(next_limit_aimd(MIN_LIMIT, 5.0), MIN_LIMIT)

    def test_limit_never_grows_above_the_maximum(self):
        self.assertEqual(next_limit_aimd(MAX_LIMIT, 0.0), MAX_LIMIT)


class LittlesLawModel(unittest.TestCase):
    def test_light_traffic_sees_only_base_latency(self):
        second = serve_one_second(arrivals=100, capacity_per_second=HEALTHY, limit=200)
        self.assertEqual((second.latency, second.succeeded, second.rejected), (BASE_LATENCY_SECONDS, 100, 0))

    def test_tiny_limit_caps_throughput_below_capacity(self):
        second = serve_one_second(arrivals=ARRIVALS, capacity_per_second=HEALTHY, limit=10)
        self.assertEqual(second.completed, 500)  # 10 in flight / 0.02 s each


if __name__ == "__main__":
    unittest.main()
