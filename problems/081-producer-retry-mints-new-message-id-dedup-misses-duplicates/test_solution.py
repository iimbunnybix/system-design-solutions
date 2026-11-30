import unittest

from solution import (Message, PublishTimeout, ShippingConsumer, message_id_for,
                      naive_publish, publish)


class FlakyBroker:
    """Stores every message, but 'loses' the ack for the first ``lost_acks`` publishes.

    That is the dangerous case: the broker has the message, the producer
    sees a timeout and retries.
    """

    def __init__(self, lost_acks: int = 1, store_on_timeout: bool = True):
        self.lost_acks = lost_acks
        self.store_on_timeout = store_on_timeout
        self.log: list[Message] = []

    def publish(self, message: Message) -> None:
        if self.lost_acks > 0:
            self.lost_acks -= 1
            if self.store_on_timeout:
                self.log.append(message)
            raise PublishTimeout()
        self.log.append(message)


def deliver_all(broker: FlakyBroker) -> ShippingConsumer:
    consumer = ShippingConsumer()
    for message in broker.log:
        consumer.handle(message)
    return consumer


class ReproduceProblem(unittest.TestCase):
    def test_retry_after_lost_ack_ships_the_order_twice(self):
        broker = FlakyBroker(lost_acks=1)
        naive_publish(broker, "order-42", "order_placed")
        self.assertEqual(deliver_all(broker).shipments, ["order-42", "order-42"])

    def test_retries_carry_different_ids(self):
        broker = FlakyBroker(lost_acks=2)
        naive_publish(broker, "order-42", "order_placed")
        self.assertEqual(len({message.message_id for message in broker.log}), 3)


class FixStableMessageId(unittest.TestCase):
    def test_retry_after_lost_ack_ships_once(self):
        broker = FlakyBroker(lost_acks=2)
        publish(broker, "order-42", "order_placed")
        self.assertEqual(len(broker.log), 3)
        self.assertEqual(deliver_all(broker).shipments, ["order-42"])

    def test_every_attempt_uses_the_same_id(self):
        broker = FlakyBroker(lost_acks=2)
        publish(broker, "order-42", "order_placed")
        self.assertEqual(len({message.message_id for message in broker.log}), 1)

    def test_republish_after_producer_restart_is_still_deduplicated(self):
        broker = FlakyBroker(lost_acks=0)
        publish(broker, "order-42", "order_placed")
        publish(broker, "order-42", "order_placed")   # outbox replay after a crash
        self.assertEqual(deliver_all(broker).shipments, ["order-42"])

    def test_different_events_of_one_order_are_not_merged(self):
        self.assertNotEqual(message_id_for("order-42", "order_placed"),
                            message_id_for("order-42", "order_cancelled"))

    def test_different_orders_get_different_ids(self):
        self.assertNotEqual(message_id_for("order-1", "order_placed"),
                            message_id_for("order-2", "order_placed"))

    def test_parts_cannot_be_shifted_to_collide(self):
        self.assertNotEqual(message_id_for("b:c", "a"), message_id_for("c", "a:b"))

    def test_gives_up_after_the_last_attempt(self):
        broker = FlakyBroker(lost_acks=5, store_on_timeout=False)
        with self.assertRaises(PublishTimeout):
            publish(broker, "order-42", "order_placed", max_attempts=3)

    def test_empty_order_id_is_rejected(self):
        with self.assertRaises(ValueError):
            message_id_for("", "order_placed")

    def test_zero_attempts_is_rejected(self):
        with self.assertRaises(ValueError):
            publish(FlakyBroker(), "order-42", "order_placed", max_attempts=0)


if __name__ == "__main__":
    unittest.main()
