import random
import unittest

from solution import (PARTITION_COUNT, CheckoutEvent, Partitioner, drain_seconds,
                      events_per_partition, find_hot_keys, hottest_partition_share,
                      naive_partition_for, partition_key_for)

EVENTS_PER_ORDER = 3  # created, paid, confirmed
CONSUMER_EVENTS_PER_SECOND = 10.0


def sale_traffic(order_count: int = 40_000, guest_share: float = 0.6,
                 seed: int = 7) -> list[CheckoutEvent]:
    """Seeded flash-sale traffic: most buyers check out as guests."""
    rng = random.Random(seed)
    events = []
    for order_number in range(order_count):
        user_id = None if rng.random() < guest_share else f"user-{rng.randrange(20_000)}"
        for _ in range(EVENTS_PER_ORDER):
            events.append(CheckoutEvent(order_id=f"order-{order_number}", user_id=user_id))
    return events


SALE = sale_traffic()


def naive_counts(events: list[CheckoutEvent]) -> list[int]:
    return events_per_partition(naive_partition_for(event) for event in events)


def fixed_counts(events: list[CheckoutEvent]) -> list[int]:
    partitioner = Partitioner()
    return events_per_partition(partitioner.partition_for(event) for event in events)


def partitions_seen_for_order(events: list[CheckoutEvent], order_id: str) -> set[int]:
    partitioner = Partitioner()
    seen = set()
    for event in events:
        partition = partitioner.partition_for(event)
        if event.order_id == order_id:
            seen.add(partition)
    return seen


class ReproduceProblem(unittest.TestCase):
    def test_all_guest_events_land_on_one_partition(self):
        guests = [event for event in SALE if event.user_id is None]
        partitions = {naive_partition_for(event) for event in guests}
        self.assertEqual(len(partitions), 1)

    def test_hottest_partition_gets_most_of_the_sale(self):
        self.assertGreater(hottest_partition_share(naive_counts(SALE)), 0.6)

    def test_backlog_takes_over_two_hours_to_drain(self):
        hours = drain_seconds(naive_counts(SALE), CONSUMER_EVENTS_PER_SECOND) / 3600
        self.assertGreater(hours, 2.0)


class FixFallbackKeyAndSpread(unittest.TestCase):
    def test_hottest_partition_is_close_to_an_even_share(self):
        even_share = 1 / PARTITION_COUNT
        self.assertLess(hottest_partition_share(fixed_counts(SALE)), even_share * 1.1)

    def test_backlog_drains_in_under_twenty_minutes(self):
        minutes = drain_seconds(fixed_counts(SALE), CONSUMER_EVENTS_PER_SECOND) / 60
        self.assertLess(minutes, 20)

    def test_guest_order_events_stay_on_one_partition(self):
        guest_order = next(event.order_id for event in SALE if event.user_id is None)
        self.assertEqual(len(partitions_seen_for_order(SALE, guest_order)), 1)

    def test_logged_in_user_keeps_all_orders_on_one_partition(self):
        events = [CheckoutEvent("order-1", "user-9"), CheckoutEvent("order-2", "user-9")]
        partitioner = Partitioner()
        self.assertEqual(partitioner.partition_for(events[0]), partitioner.partition_for(events[1]))

    def test_empty_string_user_id_is_treated_as_missing(self):
        self.assertEqual(partition_key_for(CheckoutEvent("order-5", "")), "order:order-5")

    def test_events_with_no_key_at_all_rotate_across_partitions(self):
        partitioner = Partitioner()
        keyless = CheckoutEvent(order_id=None, user_id=None)
        partitions = [partitioner.partition_for(keyless) for _ in range(PARTITION_COUNT)]
        self.assertEqual(sorted(partitions), list(range(PARTITION_COUNT)))


class FixHotKeyAlarm(unittest.TestCase):
    def test_empty_key_is_flagged_as_hot(self):
        hot = find_hot_keys((event.user_id or "") for event in SALE)
        self.assertEqual(list(hot), [""])
        self.assertGreater(hot[""], 0.6)

    def test_fixed_keys_raise_no_alarm(self):
        self.assertEqual(find_hot_keys(partition_key_for(event) for event in SALE), {})

    def test_none_keys_are_counted_too(self):
        self.assertIn("<none>", find_hot_keys([None] * 100))

    def test_small_windows_are_not_judged(self):
        self.assertEqual(find_hot_keys(["a", "a", "b"]), {})


class EdgeCases(unittest.TestCase):
    def test_no_events_has_zero_share(self):
        self.assertEqual(hottest_partition_share([0] * PARTITION_COUNT), 0.0)


if __name__ == "__main__":
    unittest.main()
