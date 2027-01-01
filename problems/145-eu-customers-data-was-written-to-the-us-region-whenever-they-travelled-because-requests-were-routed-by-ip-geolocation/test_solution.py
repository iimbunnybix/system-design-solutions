import unittest

from solution import (EU, US, HomeRegionDirectory, RegionalStore, ResidencyViolation,
                      UnknownAccount, audit_misplaced, checked_put, naive_write,
                      router_for_request)

# An EU customer places 3 orders at home in Germany, then 4 from a trip to New York.
TRIP = ["DE", "DE", "DE", "US", "US", "US", "US"]


def build_stores():
    return {EU: RegionalStore(EU), US: RegionalStore(US)}


def build_directory():
    directory = HomeRegionDirectory()
    directory.register("anna", "DE")
    directory.register("bob", "US")
    return directory


class ReproduceProblem(unittest.TestCase):
    def test_orders_placed_abroad_land_in_the_us_store(self):
        stores = build_stores()
        for number, country in enumerate(TRIP):
            naive_write(stores, country, "anna", f"order-{number}", "order")
        self.assertEqual(len(stores[EU].records_of("anna")), 3)
        self.assertEqual(len(stores[US].records_of("anna")), 4)

    def test_audit_finds_the_misplaced_orders(self):
        stores = build_stores()
        for number, country in enumerate(TRIP):
            naive_write(stores, country, "anna", f"order-{number}", "order")
        misplaced = audit_misplaced(stores, build_directory())
        self.assertEqual([record.record_id for record in misplaced],
                         ["order-3", "order-4", "order-5", "order-6"])
        self.assertTrue(all(record.found_in == US and record.home_region == EU
                            for record in misplaced))


class FixPinnedHomeRegion(unittest.TestCase):
    def setUp(self):
        self.stores = build_stores()
        self.directory = build_directory()

    def place_trip_orders(self):
        regions = []
        for number, country in enumerate(TRIP):
            router = router_for_request(country, self.directory, self.stores)
            regions.append(router.write("anna", f"order-{number}", "order"))
        return regions

    def test_every_order_is_stored_in_the_home_region(self):
        self.assertEqual(self.place_trip_orders(), [EU] * len(TRIP))
        self.assertEqual(len(self.stores[EU].records_of("anna")), 7)
        self.assertEqual(self.stores[US].records_of("anna"), {})

    def test_audit_is_clean_after_the_fix(self):
        self.place_trip_orders()
        self.assertEqual(audit_misplaced(self.stores, self.directory), [])

    def test_reads_from_abroad_see_the_whole_history(self):
        self.place_trip_orders()
        router = router_for_request("US", self.directory, self.stores)
        self.assertEqual(len(router.read_all("anna")), 7)

    def test_requests_arriving_in_another_region_are_forwarded(self):
        router = router_for_request("US", self.directory, self.stores)
        router.write("anna", "order-1", "order")
        router.write("bob", "order-2", "order")
        self.assertEqual(router.forwarded_requests, 1)

    def test_store_refuses_a_record_for_a_foreign_account(self):
        with self.assertRaises(ResidencyViolation):
            checked_put(self.stores[US], self.directory, "order-9", "anna", "order")
        self.assertEqual(self.stores[US].records, {})

    def test_home_region_does_not_move_when_signup_is_repeated_abroad(self):
        self.assertEqual(self.directory.register("anna", "US"), EU)
        self.assertEqual(self.directory.home_of("anna"), EU)

    def test_unknown_account_is_rejected_not_guessed(self):
        router = router_for_request("DE", self.directory, self.stores)
        with self.assertRaises(UnknownAccount):
            router.write("nobody", "order-1", "order")

    def test_unconfigured_country_is_an_error(self):
        with self.assertRaises(ValueError):
            router_for_request("JP", self.directory, self.stores)


if __name__ == "__main__":
    unittest.main()
