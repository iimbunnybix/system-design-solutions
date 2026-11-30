import unittest

from solution import (TARGET_UTILISATION, Region, apply_plan, capacity_aware_plan, naive_plan,
                      simulate_outage)

DISTANCES = {
    ("us-east", "us-west"): 65.0,
    ("us-east", "eu-west"): 80.0,
    ("us-west", "eu-west"): 140.0,
}


def three_regions():
    """Each region runs at 50-60% of its capacity on a normal day."""
    return [
        Region("us-east", capacity_rps=1000, load_rps=600),
        Region("us-west", capacity_rps=1000, load_rps=500),
        Region("eu-west", capacity_rps=800, load_rps=400),
    ]


def by_name(regions, name):
    return next(region for region in regions if region.name == name)


class ReproduceProblem(unittest.TestCase):
    def test_nearest_region_gets_all_traffic_and_overloads(self):
        regions = three_regions()
        plan = naive_plan(regions, by_name(regions, "us-east"), DISTANCES)
        self.assertEqual(plan.moved_rps, {"us-west": 600})
        apply_plan(regions, by_name(regions, "us-east"), plan)
        self.assertFalse(by_name(regions, "us-west").healthy)

    def test_one_region_failure_cascades_to_a_global_outage(self):
        regions = three_regions()
        lost = simulate_outage(regions, "us-east", DISTANCES, naive_plan)
        self.assertEqual(lost, ["us-east", "us-west", "eu-west"])


class FixCapacityAwareFailover(unittest.TestCase):
    def test_traffic_is_split_by_spare_capacity_nearest_first(self):
        regions = three_regions()
        plan = capacity_aware_plan(regions, by_name(regions, "us-east"), DISTANCES)
        self.assertEqual(plan.moved_rps, {"us-west": 350, "eu-west": 250})
        self.assertEqual(plan.shed_rps, 0)

    def test_no_region_is_planned_above_the_target(self):
        regions = three_regions()
        failed = by_name(regions, "us-east")
        apply_plan(regions, failed, capacity_aware_plan(regions, failed, DISTANCES))
        for region in regions:
            if region.healthy:
                self.assertLessEqual(region.load_rps, region.capacity_rps * TARGET_UTILISATION)

    def test_one_region_failure_stays_one_region(self):
        regions = three_regions()
        lost = simulate_outage(regions, "us-east", DISTANCES, capacity_aware_plan)
        self.assertEqual(lost, ["us-east"])

    def test_excess_traffic_is_shed_instead_of_overloading(self):
        regions = three_regions()
        by_name(regions, "us-east").load_rps = 900
        plan = capacity_aware_plan(regions, by_name(regions, "us-east"), DISTANCES)
        self.assertAlmostEqual(plan.shed_rps, 270)   # 900 - (350 + 280)
        self.assertEqual(simulate_outage(regions, "us-east", DISTANCES, capacity_aware_plan),
                         ["us-east"])

    def test_full_region_is_skipped(self):
        regions = three_regions()
        by_name(regions, "us-west").load_rps = 900   # already over the target
        plan = capacity_aware_plan(regions, by_name(regions, "us-east"), DISTANCES)
        self.assertNotIn("us-west", plan.moved_rps)

    def test_no_healthy_region_sheds_everything(self):
        regions = [Region("solo", 1000, 600)]
        plan = capacity_aware_plan(regions, regions[0], {})
        self.assertEqual(plan.shed_rps, 600)
        self.assertEqual(plan.moved_rps, {})

    def test_invalid_target_is_rejected(self):
        regions = three_regions()
        with self.assertRaises(ValueError):
            capacity_aware_plan(regions, regions[0], DISTANCES, target=1.5)


if __name__ == "__main__":
    unittest.main()
