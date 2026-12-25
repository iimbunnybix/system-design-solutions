import unittest

from solution import (MIN_CALLS, OPEN_SECONDS, BillingService, CircuitBreaker, FakeClock,
                      NaiveClient, PerEndpointClient, charge_success_rate)

MONTH_END_MIX = ["report", "charge", "report", "report", "charge"]   # 60% reports
NORMAL_MIX = ["report"] + ["charge"] * 9                             # 10% reports
FIVE_MINUTES = 300


def broken_reports() -> BillingService:
    return BillingService(broken_endpoints={"report"})


def success_rate(client_class, mix: list[str]) -> float:
    clock = FakeClock()
    return charge_success_rate(client_class(broken_reports(), clock), clock, mix, FIVE_MINUTES)


class ReproduceProblem(unittest.TestCase):
    def test_almost_every_charge_fails_at_month_end(self):
        # 600 charge calls, 4 succeed: the trial calls after each open period.
        self.assertAlmostEqual(success_rate(NaiveClient, MONTH_END_MIX), 4 / 600)

    def test_same_broken_endpoint_is_harmless_with_normal_traffic(self):
        self.assertEqual(success_rate(NaiveClient, NORMAL_MIX), 1.0)

    def test_healthy_charge_call_is_rejected_once_the_breaker_opens(self):
        clock = FakeClock()
        client = NaiveClient(broken_reports(), clock)
        for _ in range(MIN_CALLS):
            client.call("report")
        self.assertFalse(client.call("charge"))


class FixBreakerPerEndpoint(unittest.TestCase):
    def test_every_charge_succeeds_at_month_end(self):
        self.assertEqual(success_rate(PerEndpointClient, MONTH_END_MIX), 1.0)

    def test_broken_endpoint_is_still_cut_off(self):
        clock = FakeClock()
        client = PerEndpointClient(broken_reports(), clock)
        for _ in range(MIN_CALLS):
            client.call("report")
        self.assertIsNotNone(client.breakers["report"].opened_at)
        self.assertTrue(client.call("charge"))

    def test_each_endpoint_gets_its_own_breaker(self):
        client = PerEndpointClient(broken_reports(), FakeClock())
        self.assertIsNot(client.breaker_for("report"), client.breaker_for("charge"))
        self.assertIs(client.breaker_for("charge"), client.breaker_for("charge"))


class BreakerBehaviour(unittest.TestCase):
    def open_breaker(self, clock: FakeClock) -> CircuitBreaker:
        breaker = CircuitBreaker(clock)
        for _ in range(MIN_CALLS):
            breaker.record(False)
        return breaker

    def test_too_few_calls_do_not_open_it(self):
        breaker = CircuitBreaker(FakeClock())
        for _ in range(MIN_CALLS - 1):
            breaker.record(False)
        self.assertTrue(breaker.allow())

    def test_only_one_trial_call_after_the_open_period(self):
        clock = FakeClock()
        breaker = self.open_breaker(clock)
        clock.advance(OPEN_SECONDS)
        self.assertTrue(breaker.allow())
        self.assertFalse(breaker.allow())

    def test_successful_trial_closes_it(self):
        clock = FakeClock()
        breaker = self.open_breaker(clock)
        clock.advance(OPEN_SECONDS)
        breaker.allow()
        breaker.record(True)
        self.assertTrue(breaker.allow())
        self.assertIsNone(breaker.opened_at)


if __name__ == "__main__":
    unittest.main()
