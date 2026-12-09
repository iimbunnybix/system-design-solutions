import unittest

from solution import (MINUTE_S, RESERVATION_TTL_S, FakeClock, LeasedInventory, NaiveInventory,
                      ReservationExpired, SoldOut, plan_shoppers, simulate)

STOCK = 100
SHOPPERS = 1_000
TWO_HOURS_S = 2 * 60 * MINUTE_S
BUY_SHARE = 0.3
SEED = 7


def launch_events() -> list[tuple[float, str, str]]:
    """1,000 shoppers over two hours, 30% of them buy."""
    return plan_shoppers(SHOPPERS, TWO_HOURS_S, BUY_SHARE, SEED)


def leased_inventory(stock: int = STOCK) -> tuple[LeasedInventory, FakeClock]:
    clock = FakeClock()
    return LeasedInventory(stock, clock), clock


class ReproduceProblem(unittest.TestCase):
    def test_abandoned_cart_holds_its_unit_forever(self):
        inventory = NaiveInventory(1)
        inventory.reserve("abandoned", 1)
        with self.assertRaises(SoldOut):
            inventory.reserve("real-buyer", 1)

    def test_launch_sells_only_27_of_100_units(self):
        result = simulate(NaiveInventory(STOCK), FakeClock(), launch_events())
        self.assertEqual(result["sold"], 27)
        self.assertEqual(result["sold_out_rejections"], 900)
        self.assertEqual(result["available_at_end"], 0)


class FixWithReservationLeases(unittest.TestCase):
    def test_reservation_blocks_others_while_the_lease_is_live(self):
        inventory, clock = leased_inventory(1)
        inventory.reserve("first", 1)
        clock.advance_to(RESERVATION_TTL_S - 1)
        with self.assertRaises(SoldOut):
            inventory.reserve("second", 1)

    def test_expired_lease_returns_stock_on_the_next_read(self):
        inventory, clock = leased_inventory(1)
        inventory.reserve("abandoned", 1)
        clock.advance_to(RESERVATION_TTL_S)
        self.assertEqual(inventory.available(), 1)

    def test_checkout_after_expiry_is_rejected(self):
        inventory, clock = leased_inventory(1)
        inventory.reserve("slow", 1)
        clock.advance_to(RESERVATION_TTL_S)
        with self.assertRaises(ReservationExpired):
            inventory.checkout("slow")
        self.assertEqual(inventory.sold, 0)

    def test_checkout_activity_extends_the_lease(self):
        inventory, clock = leased_inventory(1)
        inventory.reserve("buyer", 1)
        clock.advance_to(RESERVATION_TTL_S - 1)
        inventory.touch("buyer")
        clock.advance_to(RESERVATION_TTL_S + 10 * MINUTE_S)
        self.assertEqual(inventory.checkout("buyer"), 1)

    def test_sweeper_releases_only_expired_leases(self):
        inventory, clock = leased_inventory(5)
        inventory.reserve("old", 2)
        clock.advance_to(10 * MINUTE_S)
        inventory.reserve("recent", 1)
        clock.advance_to(RESERVATION_TTL_S)
        self.assertEqual(inventory.release_expired(), 1)
        self.assertEqual(list(inventory.leases), ["recent"])

    def test_adding_more_to_a_cart_adds_to_the_lease(self):
        inventory, _clock = leased_inventory(5)
        inventory.reserve("cart", 1)
        inventory.reserve("cart", 2)
        self.assertEqual(inventory.leases["cart"].quantity, 3)
        self.assertEqual(inventory.available(), 2)

    def test_stock_is_never_oversold(self):
        inventory, _clock = leased_inventory(2)
        inventory.reserve("a", 2)
        with self.assertRaises(SoldOut):
            inventory.reserve("b", 1)

    def test_launch_sells_95_units_with_leases(self):
        inventory, clock = leased_inventory()
        result = simulate(inventory, clock, launch_events())
        self.assertEqual(result["sold"], 95)
        self.assertEqual(result["sold_out_rejections"], 696)
        self.assertLessEqual(result["sold"] + result["available_at_end"], STOCK)


if __name__ == "__main__":
    unittest.main()
