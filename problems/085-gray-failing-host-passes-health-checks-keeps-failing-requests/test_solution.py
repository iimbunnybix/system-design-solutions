import unittest

from solution import (BASE_EJECTION_SECONDS, MAX_EJECTION_SECONDS, FlakyBackend,
                      NaiveRoundRobinBalancer, OutlierDetectingBalancer, run_traffic)

HEALTHY_ERROR_RATE = 0.005
GRAY_ERROR_RATE = 0.40
REQUESTS = 60_000               # 10 minutes at 100 requests/s
INTERVAL_SECONDS = 0.01


def make_fleet(gray_error_rate: float = GRAY_ERROR_RATE) -> list[FlakyBackend]:
    """Three healthy hosts and one gray host (host-d), each with its own seed."""
    return [
        FlakyBackend("host-a", HEALTHY_ERROR_RATE, seed=1),
        FlakyBackend("host-b", HEALTHY_ERROR_RATE, seed=2),
        FlakyBackend("host-c", HEALTHY_ERROR_RATE, seed=3),
        FlakyBackend("host-d", gray_error_rate, seed=4),
    ]


def feed_failures(balancer: OutlierDetectingBalancer, backend: FlakyBackend,
                  count: int, now: float) -> None:
    """Record ``count`` failed requests for one host at time ``now``."""
    for _ in range(count):
        balancer.record(backend, False, now)


class ReproduceProblem(unittest.TestCase):
    def test_gray_host_passes_its_health_check(self):
        self.assertTrue(make_fleet()[3].health_check())

    def test_round_robin_keeps_sending_a_quarter_of_traffic_to_the_gray_host(self):
        result = run_traffic(NaiveRoundRobinBalancer(make_fleet()), REQUESTS, INTERVAL_SECONDS)
        self.assertEqual(result.served_by["host-d"], 15_000)

    def test_one_gray_host_fails_over_ten_percent_of_all_requests(self):
        result = run_traffic(NaiveRoundRobinBalancer(make_fleet()), REQUESTS, INTERVAL_SECONDS)
        self.assertEqual(result.failed, 6_354)
        self.assertGreater(result.failure_rate(), 0.10)


class FixWithOutlierDetection(unittest.TestCase):
    def test_failure_rate_drops_below_one_percent(self):
        result = run_traffic(OutlierDetectingBalancer(make_fleet()), REQUESTS, INTERVAL_SECONDS)
        self.assertEqual(result.failed, 389)
        self.assertLess(result.failure_rate(), 0.01)

    def test_gray_host_receives_almost_no_traffic(self):
        result = run_traffic(OutlierDetectingBalancer(make_fleet()), REQUESTS, INTERVAL_SECONDS)
        self.assertEqual(result.served_by["host-d"], 100)

    def test_healthy_hosts_are_never_ejected(self):
        balancer = OutlierDetectingBalancer(make_fleet())
        run_traffic(balancer, REQUESTS, INTERVAL_SECONDS)
        for name in ("host-a", "host-b", "host-c"):
            self.assertEqual(balancer.states[name].ejection_count, 0)

    def test_host_is_not_judged_before_its_window_is_full(self):
        fleet = make_fleet()
        balancer = OutlierDetectingBalancer(fleet)
        feed_failures(balancer, fleet[3], count=19, now=0.0)
        self.assertEqual(balancer.ejected_hosts(0.0), [])
        feed_failures(balancer, fleet[3], count=1, now=0.0)
        self.assertEqual(balancer.ejected_hosts(0.0), ["host-d"])

    def test_ejected_host_returns_after_the_ejection_time(self):
        fleet = make_fleet()
        balancer = OutlierDetectingBalancer(fleet)
        feed_failures(balancer, fleet[3], count=20, now=0.0)
        self.assertEqual(balancer.ejected_hosts(BASE_EJECTION_SECONDS - 0.01), ["host-d"])
        self.assertEqual(balancer.ejected_hosts(BASE_EJECTION_SECONDS), [])

    def test_relapsing_host_is_ejected_for_longer_each_time_up_to_the_cap(self):
        fleet = make_fleet()
        balancer = OutlierDetectingBalancer(fleet)
        state = balancer.states["host-d"]
        now = 0.0
        durations = []
        for _ in range(6):
            feed_failures(balancer, fleet[3], count=20, now=now)
            durations.append(state.ejected_until - now)
            now = state.ejected_until
        self.assertEqual(durations, [30.0, 60.0, 120.0, 240.0, MAX_EJECTION_SECONDS,
                                     MAX_EJECTION_SECONDS])

    def test_recovered_host_is_not_re_ejected_by_old_failures(self):
        fleet = make_fleet()
        balancer = OutlierDetectingBalancer(fleet)
        feed_failures(balancer, fleet[3], count=20, now=0.0)
        balancer.record(fleet[3], True, BASE_EJECTION_SECONDS)
        self.assertEqual(balancer.ejected_hosts(BASE_EJECTION_SECONDS), [])

    def test_shared_overload_never_ejects_more_than_half_the_fleet(self):
        fleet = [FlakyBackend(f"host-{index}", 0.5, seed=index) for index in range(4)]
        balancer = OutlierDetectingBalancer(fleet)
        for backend in fleet:
            feed_failures(balancer, backend, count=20, now=0.0)
        self.assertEqual(len(balancer.ejected_hosts(0.0)), 2)

    def test_traffic_keeps_flowing_when_every_host_is_failing(self):
        fleet = [FlakyBackend(f"host-{index}", 0.5, seed=index) for index in range(4)]
        result = run_traffic(OutlierDetectingBalancer(fleet), 1_000, INTERVAL_SECONDS)
        self.assertEqual(result.total, 1_000)


if __name__ == "__main__":
    unittest.main()
