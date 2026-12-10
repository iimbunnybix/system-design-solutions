import unittest

from solution import (CANCELLED, CREATED, Topic, fenced_consume, final_order_states,
                      naive_consume, partition_for)

OLD_PARTITIONS = 4
NEW_PARTITIONS = 8
BACKLOG = 100


def key_that_moves() -> str:
    """An order id whose partition changes when going from 4 to 8 partitions."""
    for number in range(1000):
        key = f"order-{number}"
        if partition_for(key, OLD_PARTITIONS) != partition_for(key, NEW_PARTITIONS):
            return key
    raise AssertionError("no moving key found")


def key_that_stays() -> str:
    for number in range(1000):
        key = f"order-{number}"
        if partition_for(key, OLD_PARTITIONS) == partition_for(key, NEW_PARTITIONS):
            return key
    raise AssertionError("no staying key found")


def sale_day_topic(order_key: str) -> Topic:
    """A backlog of other orders, then this order is created, then the resize,
    then the customer cancels it."""
    topic = Topic(OLD_PARTITIONS)
    for number in range(BACKLOG * OLD_PARTITIONS):
        topic.append(f"backlog-{number}", CREATED)
    topic.append(order_key, CREATED)
    topic.resize(NEW_PARTITIONS)
    topic.append(order_key, CANCELLED)
    return topic


def events_for(processed, key: str) -> list[str]:
    return [record.event for record in processed if record.key == key]


class ReproduceProblem(unittest.TestCase):
    def test_cancel_is_processed_before_create_after_resize(self):
        key = key_that_moves()
        processed = naive_consume(sale_day_topic(key))
        self.assertEqual(events_for(processed, key), [CANCELLED, CREATED])

    def test_cancelled_order_ends_up_active_and_ships(self):
        key = key_that_moves()
        states = final_order_states(naive_consume(sale_day_topic(key)))
        self.assertEqual(states[key], CREATED)

    def test_order_whose_partition_did_not_move_is_fine(self):
        key = key_that_stays()
        processed = naive_consume(sale_day_topic(key))
        self.assertEqual(events_for(processed, key), [CREATED, CANCELLED])


class FixFencedConsume(unittest.TestCase):
    def test_events_keep_their_order_across_the_resize(self):
        key = key_that_moves()
        processed = fenced_consume(sale_day_topic(key))
        self.assertEqual(events_for(processed, key), [CREATED, CANCELLED])

    def test_cancelled_order_stays_cancelled(self):
        key = key_that_moves()
        states = final_order_states(fenced_consume(sale_day_topic(key)))
        self.assertEqual(states[key], CANCELLED)

    def test_every_record_is_processed_exactly_once(self):
        topic = sale_day_topic(key_that_moves())
        total = sum(len(records) for records in topic.partitions)
        processed = fenced_consume(topic)
        self.assertEqual(len(processed), total)
        self.assertEqual(len(set(map(id, processed))), total)

    def test_new_generation_waits_until_old_backlog_is_drained(self):
        processed = fenced_consume(sale_day_topic(key_that_moves()))
        generations = [record.generation for record in processed]
        self.assertEqual(generations, sorted(generations))

    def test_topic_without_resize_is_consumed_like_before(self):
        topic = Topic(OLD_PARTITIONS)
        for number in range(20):
            topic.append(f"order-{number}", CREATED)
        self.assertEqual(fenced_consume(topic), naive_consume(topic))


if __name__ == "__main__":
    unittest.main()
