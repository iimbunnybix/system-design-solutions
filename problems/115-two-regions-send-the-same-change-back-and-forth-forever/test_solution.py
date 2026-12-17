import unittest

from solution import Change, NaiveRegion, Region, exchange_changes, is_newer, run_rounds

ROUNDS = 1_000
PRICE = "price"


class ReproduceProblem(unittest.TestCase):
    def test_one_edit_is_sent_in_every_round_forever(self):
        europe, america = NaiveRegion("europe"), NaiveRegion("america")
        europe.write(PRICE, "10")
        self.assertEqual(run_rounds(europe, america, ROUNDS), ROUNDS)

    def test_every_new_edit_adds_more_endless_traffic(self):
        europe, america = NaiveRegion("europe"), NaiveRegion("america")
        for number in range(50):
            europe.write(f"product-{number}", "10")
        self.assertEqual(run_rounds(europe, america, ROUNDS), 50 * ROUNDS)

    def test_two_edits_at_the_same_time_make_the_price_flip(self):
        europe, america = NaiveRegion("europe"), NaiveRegion("america")
        europe.write(PRICE, "10")
        america.write(PRICE, "12")
        seen_in_europe = []
        for _ in range(4):
            exchange_changes(europe, america)
            seen_in_europe.append(europe.value_of(PRICE))
        self.assertEqual(seen_in_europe, ["12", "10", "12", "10"])


class FixNoEcho(unittest.TestCase):
    def setUp(self):
        self.europe, self.america = Region("europe"), Region("america")

    def test_one_edit_is_sent_exactly_once(self):
        self.europe.write(PRICE, "10")
        self.assertEqual(run_rounds(self.europe, self.america, ROUNDS), 1)
        self.assertEqual(self.america.value_of(PRICE), "10")

    def test_edits_travel_in_both_directions(self):
        self.europe.write("name", "Chair")
        self.america.write(PRICE, "12")
        self.assertEqual(run_rounds(self.europe, self.america, ROUNDS), 2)
        self.assertEqual(self.europe.data, self.america.data)

    def test_reply_to_a_received_change_wins_in_both_regions(self):
        self.europe.write(PRICE, "10")
        exchange_changes(self.europe, self.america)
        self.america.write(PRICE, "12")
        exchange_changes(self.europe, self.america)
        self.assertEqual(self.europe.value_of(PRICE), "12")
        self.assertEqual(self.america.value_of(PRICE), "12")


class FixSimultaneousEdits(unittest.TestCase):
    def test_both_regions_keep_the_same_value(self):
        europe, america = Region("europe"), Region("america")
        europe.write(PRICE, "10")
        america.write(PRICE, "12")
        self.assertEqual(run_rounds(europe, america, ROUNDS), 2)
        self.assertEqual(europe.value_of(PRICE), america.value_of(PRICE))

    def test_late_old_change_does_not_replace_a_newer_one(self):
        europe = Region("europe")
        europe.receive(Change(PRICE, "new", 2, "america"))
        europe.receive(Change(PRICE, "old", 1, "america"))
        self.assertEqual(europe.value_of(PRICE), "new")

    def test_same_change_delivered_twice_is_harmless(self):
        europe = Region("europe")
        change = Change(PRICE, "12", 1, "america")
        europe.receive(change)
        europe.receive(change)
        self.assertEqual(europe.data, {PRICE: change})

    def test_higher_version_beats_the_region_name(self):
        older = Change(PRICE, "10", 1, "europe")
        newer = Change(PRICE, "12", 2, "america")
        self.assertTrue(is_newer(newer, older))
        self.assertFalse(is_newer(older, newer))


if __name__ == "__main__":
    unittest.main()
