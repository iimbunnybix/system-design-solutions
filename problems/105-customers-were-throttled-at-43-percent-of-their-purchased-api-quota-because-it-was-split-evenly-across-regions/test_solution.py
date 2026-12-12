import unittest

from solution import (GLOBAL_LIMIT_PER_SECOND, MIN_SHARE_PER_REGION, REBALANCE_INTERVAL_SECONDS,
                      REGIONS, RegionLimiter, concentrated_demand, demand_weighted_allocation,
                      follow_the_sun_demand, simulate, static_allocation)

RUN_SECONDS = 120


def quiet_demand(second: int) -> dict[str, int]:
    """Every region sends only a trickle."""
    return {region: 5 for region in REGIONS}


class ReproduceProblem(unittest.TestCase):
    def test_static_split_gives_each_region_one_fifth(self):
        self.assertEqual(static_allocation(REGIONS, GLOBAL_LIMIT_PER_SECOND),
                         {region: 200 for region in REGIONS})

    def test_customer_is_capped_at_430_of_1000_requests_per_second(self):
        result = simulate(concentrated_demand, RUN_SECONDS, rebalance=False)
        self.assertEqual(result.max_served_in_one_second, 430)

    def test_more_than_half_of_requests_are_throttled(self):
        result = simulate(concentrated_demand, RUN_SECONDS, rebalance=False)
        self.assertAlmostEqual(result.served_fraction(), 0.439, places=3)


class FixDemandWeightedAllocation(unittest.TestCase):
    def test_busy_region_gets_most_of_the_quota(self):
        allocation = demand_weighted_allocation(concentrated_demand(0), GLOBAL_LIMIT_PER_SECOND)
        self.assertEqual(allocation["us-east"], 692)
        self.assertEqual(allocation["eu-west"], 247)

    def test_quiet_regions_keep_their_floor(self):
        allocation = demand_weighted_allocation(concentrated_demand(0), GLOBAL_LIMIT_PER_SECOND)
        self.assertEqual(allocation["af-south"], MIN_SHARE_PER_REGION)

    def test_allocation_never_exceeds_the_global_limit(self):
        demand = {"us-east": 999, "eu-west": 333, "ap-south": 7, "sa-east": 1, "af-south": 0}
        allocation = demand_weighted_allocation(demand, GLOBAL_LIMIT_PER_SECOND)
        self.assertLessEqual(sum(allocation.values()), GLOBAL_LIMIT_PER_SECOND)

    def test_no_demand_spreads_the_limit_evenly(self):
        allocation = demand_weighted_allocation({region: 0 for region in REGIONS},
                                                GLOBAL_LIMIT_PER_SECOND)
        self.assertEqual(set(allocation.values()), {200})

    def test_floors_larger_than_the_limit_are_rejected(self):
        with self.assertRaises(ValueError):
            demand_weighted_allocation({region: 0 for region in REGIONS}, 50, floor=20)


class FixRebalancingSimulation(unittest.TestCase):
    def test_after_first_rebalance_customer_gets_969_requests_per_second(self):
        result = simulate(concentrated_demand, RUN_SECONDS, rebalance=True)
        self.assertEqual(result.max_served_in_one_second, 969)

    def test_almost_all_requests_are_served(self):
        result = simulate(concentrated_demand, RUN_SECONDS, rebalance=True)
        self.assertAlmostEqual(result.served_fraction(), 0.943, places=3)

    def test_quota_sum_and_served_rate_never_exceed_the_global_limit(self):
        result = simulate(follow_the_sun_demand, RUN_SECONDS, rebalance=True)
        self.assertLessEqual(result.max_quota_sum, GLOBAL_LIMIT_PER_SECOND)
        self.assertLessEqual(result.max_served_in_one_second, GLOBAL_LIMIT_PER_SECOND)

    def test_quota_follows_traffic_when_busy_region_moves(self):
        result = simulate(follow_the_sun_demand, RUN_SECONDS, rebalance=True)
        self.assertAlmostEqual(result.served_fraction(), 0.886, places=3)

    def test_reporting_served_instead_of_attempted_hides_demand(self):
        honest = simulate(follow_the_sun_demand, RUN_SECONDS, rebalance=True)
        served_only = simulate(follow_the_sun_demand, RUN_SECONDS, rebalance=True,
                               report_attempted=False)
        self.assertAlmostEqual(served_only.served_fraction(), 0.574, places=3)
        self.assertLess(served_only.served, honest.served)

    def test_quiet_traffic_is_never_throttled(self):
        result = simulate(quiet_demand, RUN_SECONDS, rebalance=True)
        self.assertEqual(result.served_fraction(), 1.0)


class FixRegionLimiter(unittest.TestCase):
    def test_limiter_serves_at_most_its_quota(self):
        limiter = RegionLimiter(quota=100)
        self.assertEqual(limiter.handle_second(250), 100)

    def test_report_counts_rejected_requests_and_resets(self):
        limiter = RegionLimiter(quota=100)
        for _ in range(REBALANCE_INTERVAL_SECONDS):
            limiter.handle_second(250)
        self.assertEqual(limiter.take_report(), 250 * REBALANCE_INTERVAL_SECONDS)
        self.assertEqual(limiter.take_report(), 0)


if __name__ == "__main__":
    unittest.main()
