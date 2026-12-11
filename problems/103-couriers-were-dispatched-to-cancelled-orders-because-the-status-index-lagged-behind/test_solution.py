import unittest

from solution import (ASSIGNED, CANCELLED, READY, OrderStore, dispatch, naive_dispatch,
                      still_ready_orders)


def store_with_ready_orders(*order_ids: str) -> OrderStore:
    """Orders marked READY with the index fully caught up."""
    store = OrderStore()
    for order_id in order_ids:
        store.put(order_id, READY)
    store.replicate_index()
    return store


class ReproduceProblem(unittest.TestCase):
    def test_courier_is_sent_to_an_order_cancelled_moments_ago(self):
        store = store_with_ready_orders("o1", "o2")
        store.put("o1", CANCELLED)          # index has not caught up yet
        assignments = naive_dispatch(store, ["alice", "bob"])
        self.assertIn("o1", assignments)

    def test_cancelled_order_is_overwritten_as_assigned(self):
        store = store_with_ready_orders("o1")
        store.put("o1", CANCELLED)
        naive_dispatch(store, ["alice"])
        self.assertEqual(store.get("o1").status, ASSIGNED)

    def test_two_dispatchers_both_assign_the_same_order(self):
        store = store_with_ready_orders("o1")
        first = naive_dispatch(store, ["alice"])
        second = naive_dispatch(store, ["bob"])  # index still says READY
        self.assertEqual((first, second), ({"o1": "alice"}, {"o1": "bob"}))


class FixRecheckAndConditionalWrite(unittest.TestCase):
    def test_cancelled_order_is_skipped(self):
        store = store_with_ready_orders("o1", "o2")
        store.put("o1", CANCELLED)
        self.assertEqual(dispatch(store, ["alice", "bob"]), {"o2": "alice"})
        self.assertEqual(store.get("o1").status, CANCELLED)

    def test_second_dispatcher_does_not_reassign(self):
        store = store_with_ready_orders("o1")
        self.assertEqual(dispatch(store, ["alice"]), {"o1": "alice"})
        self.assertEqual(dispatch(store, ["bob"]), {})
        self.assertEqual(store.get("o1").courier, "alice")

    def test_conditional_write_rejects_order_that_changed_after_recheck(self):
        store = store_with_ready_orders("o1")
        store.put("o1", CANCELLED)  # cancel lands between re-check and write
        self.assertFalse(store.assign_if_ready("o1", "alice"))

    def test_recheck_keeps_orders_that_still_match(self):
        store = store_with_ready_orders("o1", "o2", "o3")
        store.put("o2", ASSIGNED)
        self.assertEqual(still_ready_orders(store), ["o1", "o3"])

    def test_unused_courier_is_kept_for_next_round(self):
        store = store_with_ready_orders("o1")
        self.assertEqual(dispatch(store, ["alice", "bob"]), {"o1": "alice"})

    def test_index_catches_up_after_replication(self):
        store = store_with_ready_orders("o1")
        store.put("o1", CANCELLED)
        store.replicate_index()
        self.assertEqual(store.query_index(READY), [])


if __name__ == "__main__":
    unittest.main()
