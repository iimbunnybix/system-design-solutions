import unittest

from solution import FlakyOrderStore, KeyOrderedConsumer, OrderEvent, consume, naive_consume


def order_42_events() -> list[OrderEvent]:
    """Order 42 is paid, then cancelled; order 7 is unrelated and in between."""
    return [
        OrderEvent("42", 1, "CREATED"),
        OrderEvent("42", 2, "PAID"),
        OrderEvent("7", 1, "CREATED"),
        OrderEvent("42", 3, "CANCELLED"),
        OrderEvent("7", 2, "PAID"),
    ]


def store_where_payment_times_out() -> FlakyOrderStore:
    return FlakyOrderStore(fail_once={("42", 2)})


class ReproduceProblem(unittest.TestCase):
    def test_cancelled_order_ends_up_paid(self):
        store = store_where_payment_times_out()
        naive_consume(store, order_42_events())
        self.assertEqual(store.statuses["42"], "PAID")

    def test_events_were_applied_out_of_order(self):
        store = store_where_payment_times_out()
        naive_consume(store, order_42_events())
        order_42 = [sequence for order_id, sequence in store.applied if order_id == "42"]
        self.assertEqual(order_42, [1, 3, 2])


class FixKeepsPerOrderSequence(unittest.TestCase):
    def test_cancelled_order_stays_cancelled(self):
        store = store_where_payment_times_out()
        consume(store, order_42_events())
        self.assertEqual(store.statuses["42"], "CANCELLED")

    def test_order_events_are_applied_in_sequence(self):
        store = store_where_payment_times_out()
        consume(store, order_42_events())
        order_42 = [sequence for order_id, sequence in store.applied if order_id == "42"]
        self.assertEqual(order_42, [1, 2, 3])

    def test_other_orders_are_not_held_up(self):
        store = store_where_payment_times_out()
        consumer = KeyOrderedConsumer(store)
        for event in order_42_events():
            consumer.handle(event)
        self.assertEqual(store.statuses["7"], "PAID")
        self.assertEqual(consumer.blocked_orders(), ["42"])

    def test_no_failures_means_nothing_is_parked(self):
        consumer = consume(FlakyOrderStore(), order_42_events())
        self.assertEqual(consumer.blocked_orders(), [])


class FixRetryBehaviour(unittest.TestCase):
    def test_order_stays_blocked_while_its_retry_keeps_failing(self):
        store = store_where_payment_times_out()
        consumer = KeyOrderedConsumer(store)
        for event in order_42_events():
            consumer.handle(event)
        store.fail_once.add(("42", 2))  # fails again on the first retry round
        consumer.retry_parked()
        self.assertEqual(store.statuses["42"], "CREATED")
        consumer.retry_parked()
        self.assertEqual(store.statuses["42"], "CANCELLED")

    def test_failure_of_a_later_parked_event_keeps_the_rest_behind_it(self):
        store = FlakyOrderStore(fail_once={("42", 2)})
        consumer = KeyOrderedConsumer(store)
        for event in order_42_events():
            consumer.handle(event)
        store.fail_once.add(("42", 3))
        consumer.retry_parked()
        self.assertEqual(store.statuses["42"], "PAID")
        self.assertEqual(consumer.blocked_orders(), ["42"])

    def test_unrecovered_orders_are_reported_after_the_retry_rounds(self):
        store = store_where_payment_times_out()
        consumer = consume(store, order_42_events(), retry_rounds=0)
        self.assertEqual(consumer.blocked_orders(), ["42"])


if __name__ == "__main__":
    unittest.main()
