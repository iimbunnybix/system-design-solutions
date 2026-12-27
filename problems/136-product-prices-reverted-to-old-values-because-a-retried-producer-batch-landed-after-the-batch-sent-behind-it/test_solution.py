import unittest

from solution import (Ack, Batch, FakeNetwork, NaiveBroker, SequencedBroker, current_prices,
                      deliver, publish)

FIRST_TRY = 1


def price_changes() -> list[Batch]:
    """Morning repricing: the same products change price in consecutive batches."""
    return [
        Batch(0, (("kettle", 2999), ("toaster", 4999))),
        Batch(1, (("kettle", 2499),)),
        Batch(2, (("toaster", 3999), ("blender", 7999))),
    ]


LATEST_PRICES = {"kettle": 2499, "toaster": 3999, "blender": 7999}


def first_batch_times_out() -> FakeNetwork:
    """Batch 0's first request never reaches the broker; batches 1 and 2 do."""
    return FakeNetwork(lost_requests={(0, FIRST_TRY)})


class ReproduceProblem(unittest.TestCase):
    def test_retried_batch_is_appended_after_later_batches(self):
        broker = NaiveBroker()
        publish(price_changes(), broker, first_batch_times_out())
        self.assertEqual([batch.sequence for batch in broker.log], [1, 2, 0])

    def test_consumers_end_up_with_the_old_prices(self):
        broker = NaiveBroker()
        publish(price_changes(), broker, first_batch_times_out())
        self.assertEqual(current_prices(broker.log), {"kettle": 2999, "toaster": 4999,
                                                      "blender": 7999})

    def test_lost_reply_writes_the_batch_twice(self):
        broker = NaiveBroker()
        publish(price_changes(), broker, FakeNetwork(lost_replies={(1, FIRST_TRY)}))
        self.assertEqual([batch.sequence for batch in broker.log], [0, 1, 2, 1])


class FixSequencedAppends(unittest.TestCase):
    def test_log_keeps_send_order_after_a_retry(self):
        broker = SequencedBroker()
        publish(price_changes(), broker, first_batch_times_out())
        self.assertEqual([batch.sequence for batch in broker.log], [0, 1, 2])

    def test_consumers_end_up_with_the_latest_prices(self):
        broker = SequencedBroker()
        publish(price_changes(), broker, first_batch_times_out())
        self.assertEqual(current_prices(broker.log), LATEST_PRICES)

    def test_early_batch_is_rejected_as_out_of_order(self):
        broker = SequencedBroker()
        self.assertEqual(broker.receive(price_changes()[1]), Ack.OUT_OF_ORDER)
        self.assertEqual(broker.log, [])

    def test_retry_after_lost_reply_is_acknowledged_but_not_written_again(self):
        broker = SequencedBroker()
        publish(price_changes(), broker, FakeNetwork(lost_replies={(1, FIRST_TRY)}))
        self.assertEqual([batch.sequence for batch in broker.log], [0, 1, 2])

    def test_duplicate_is_reported_as_success(self):
        broker = SequencedBroker()
        network = FakeNetwork()
        deliver(broker, network, price_changes()[0], attempt=1)
        self.assertEqual(deliver(broker, network, price_changes()[0], attempt=2), Ack.DUPLICATE)

    def test_several_failures_still_end_in_order(self):
        broker = SequencedBroker()
        network = FakeNetwork(lost_requests={(0, 1), (0, 2), (2, 1)}, lost_replies={(1, 2)})
        publish(price_changes(), broker, network)
        self.assertEqual([batch.sequence for batch in broker.log], [0, 1, 2])
        self.assertEqual(current_prices(broker.log), LATEST_PRICES)

    def test_batch_that_never_gets_through_raises(self):
        lost_forever = {(0, attempt) for attempt in range(1, 11)}
        with self.assertRaises(TimeoutError):
            publish(price_changes(), SequencedBroker(), FakeNetwork(lost_requests=lost_forever))


if __name__ == "__main__":
    unittest.main()
