import unittest

from solution import (ORIGINAL_LAYOUT, chance_writes_stop, layout_problems, majority,
                      naive_add_voter, node_failures_tolerated, plan_layout,
                      survives_zone_outage, zones_whose_loss_stops_writes)

THREE_ZONES = ["zone-a", "zone-b", "zone-c"]


def four_voter_layout() -> dict[str, int]:
    """The layout after the team added a 4th voter to zone-b."""
    return naive_add_voter(ORIGINAL_LAYOUT, "zone-b")


class ReproduceProblem(unittest.TestCase):
    def test_original_layout_dies_with_zone_a(self):
        self.assertEqual(zones_whose_loss_stops_writes(ORIGINAL_LAYOUT), ["zone-a"])

    def test_fourth_voter_makes_either_zone_outage_fatal(self):
        self.assertEqual(zones_whose_loss_stops_writes(four_voter_layout()),
                         ["zone-a", "zone-b"])

    def test_four_voters_tolerate_no_more_failures_than_three(self):
        self.assertEqual(node_failures_tolerated(four_voter_layout()), 1)
        self.assertEqual(node_failures_tolerated(ORIGINAL_LAYOUT), 1)

    def test_majority_of_four_is_three(self):
        self.assertEqual(majority(4), 3)

    def test_four_voters_stop_writes_about_twice_as_often_as_three(self):
        self.assertAlmostEqual(chance_writes_stop(3), 0.000298, places=6)
        self.assertAlmostEqual(chance_writes_stop(4), 0.000592, places=6)


class FixCheckLayout(unittest.TestCase):
    def test_four_voter_layout_is_reported_unsafe(self):
        problems = layout_problems(four_voter_layout())
        self.assertEqual(len(problems), 3)
        self.assertIn("4 voters tolerate 1 failure(s)", problems[0])

    def test_witness_in_third_zone_survives_any_zone_outage(self):
        layout = {"zone-a": 2, "zone-b": 2, "witness-c": 1}
        self.assertEqual(layout_problems(layout), [])
        self.assertEqual(node_failures_tolerated(layout), 2)

    def test_losing_a_zone_with_no_voters_is_harmless(self):
        layout = {"zone-a": 1, "zone-b": 1, "zone-c": 1, "zone-d": 0}
        self.assertTrue(survives_zone_outage(layout, "zone-d"))

    def test_five_voters_stop_writes_far_less_often_than_three(self):
        self.assertLess(chance_writes_stop(5), chance_writes_stop(3) / 30)


class FixPlanLayout(unittest.TestCase):
    def test_five_voters_spread_two_two_one(self):
        self.assertEqual(plan_layout(5, THREE_ZONES),
                         {"zone-a": 2, "zone-b": 2, "zone-c": 1})

    def test_planned_layouts_survive_every_zone_outage(self):
        for voters in (3, 5, 7, 9):
            layout = plan_layout(voters, THREE_ZONES)
            self.assertEqual(zones_whose_loss_stops_writes(layout), [])

    def test_even_voter_count_is_refused(self):
        with self.assertRaises(ValueError):
            plan_layout(4, THREE_ZONES)

    def test_two_zones_are_refused(self):
        with self.assertRaises(ValueError):
            plan_layout(5, ["zone-a", "zone-b"])

    def test_single_voter_cannot_survive_losing_its_zone(self):
        with self.assertRaises(ValueError):
            plan_layout(1, THREE_ZONES)


if __name__ == "__main__":
    unittest.main()
