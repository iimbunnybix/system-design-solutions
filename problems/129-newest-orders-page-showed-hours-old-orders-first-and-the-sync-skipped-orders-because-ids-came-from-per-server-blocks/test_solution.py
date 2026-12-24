import unittest

from solution import (SETTLE_SECONDS, AppServer, IdBlockAllocator, Order, cursor_after,
                      latest, naive_latest, naive_sync_since, sync_since)

FIRST_SYNC_AT = 250
SECOND_SYNC_AT = 600


def shop_orders() -> list[Order]:
    """Two app servers; app-2 reserved the second block, so its ids start at 1001."""
    allocator = IdBlockAllocator()
    app_1 = AppServer("app-1", allocator)
    app_2 = AppServer("app-2", allocator)
    timeline = [(50, app_1), (100, app_2), (200, app_1), (300, app_1), (400, app_2), (500, app_1)]
    orders = []
    for created_at, server in timeline:
        orders.append(Order(server.next_id(), created_at, server.name))
    return orders


def visible_at(orders: list[Order], moment: int) -> list[Order]:
    """The orders that exist when a sync runs at `moment`."""
    return [order for order in orders if order.created_at < moment]


def ids(orders: list[Order]) -> list[int]:
    return [order.order_id for order in orders]


class ReproduceProblem(unittest.TestCase):
    def test_ids_are_unique_but_not_in_time_order(self):
        self.assertEqual(ids(shop_orders()), [1, 1001, 2, 3, 1002, 4])

    def test_latest_page_puts_an_old_order_above_newer_ones(self):
        page = naive_latest(shop_orders(), limit=3)
        self.assertEqual([order.created_at for order in page], [400, 100, 500])

    def test_sync_by_last_id_skips_orders_forever(self):
        orders = shop_orders()
        first = naive_sync_since(visible_at(orders, FIRST_SYNC_AT), 0)
        second = naive_sync_since(orders, max(ids(first)))
        delivered = set(ids(first) + ids(second))
        self.assertEqual(set(ids(orders)) - delivered, {3, 4})


class FixOrdersByTime(unittest.TestCase):
    def test_latest_page_is_newest_first(self):
        page = latest(shop_orders(), limit=3)
        self.assertEqual([order.created_at for order in page], [500, 400, 300])

    def test_sync_with_composite_cursor_delivers_every_order_once(self):
        orders = shop_orders()
        first = sync_since(visible_at(orders, FIRST_SYNC_AT), None, now=FIRST_SYNC_AT)
        second = sync_since(orders, cursor_after(first, None), now=SECOND_SYNC_AT)
        self.assertEqual(ids(first) + ids(second), [1, 1001, 2, 3, 1002, 4])

    def test_paging_through_latest_returns_every_order_exactly_once(self):
        orders = shop_orders()
        seen: list[int] = []
        cursor = None
        while True:
            page = latest(orders, limit=2, before=cursor)
            if not page:
                break
            seen.extend(ids(page))
            cursor = cursor_after(page, cursor)
        self.assertEqual(seen, [4, 1002, 3, 2, 1001, 1])


class FixEdgeCases(unittest.TestCase):
    def test_same_second_orders_are_ordered_by_id(self):
        orders = [Order(1500, 60, "app-2"), Order(7, 60, "app-1")]
        self.assertEqual(ids(sync_since(orders, None, now=100)), [7, 1500])

    def test_orders_younger_than_the_settle_time_wait_for_the_next_sync(self):
        orders = [Order(1500, 60, "app-2")]
        self.assertEqual(sync_since(orders, None, now=60 + SETTLE_SECONDS - 1), [])
        self.assertEqual(ids(sync_since(orders, None, now=60 + SETTLE_SECONDS)), [1500])

    def test_smaller_id_committed_late_in_the_same_second_is_not_skipped(self):
        # Order 7 of second 60 becomes visible a moment after order 1500.
        early = [Order(1500, 60, "app-2")]
        late = early + [Order(7, 60, "app-1")]
        first = sync_since(early, None, now=61)
        second = sync_since(late, cursor_after(first, None), now=70)
        self.assertEqual(ids(first) + ids(second), [7, 1500])

    def test_empty_sync_keeps_the_previous_cursor(self):
        self.assertEqual(cursor_after([], (500, 4)), (500, 4))

    def test_allocator_hands_out_non_overlapping_blocks(self):
        allocator = IdBlockAllocator(block_size=3)
        self.assertEqual(list(allocator.reserve_block()), [1, 2, 3])
        self.assertEqual(list(allocator.reserve_block()), [4, 5, 6])

    def test_server_reserves_a_new_block_when_its_block_runs_out(self):
        allocator = IdBlockAllocator(block_size=2)
        server = AppServer("app-1", allocator)
        self.assertEqual([server.next_id() for _ in range(3)], [1, 2, 3])


if __name__ == "__main__":
    unittest.main()
