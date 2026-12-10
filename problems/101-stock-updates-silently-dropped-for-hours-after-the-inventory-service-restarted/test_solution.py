import unittest

from solution import (ACCEPTED, DUPLICATE, STALE_EPOCH, DedupConsumer,
                      EpochRegistry, NaiveDedupConsumer, Producer)

PRODUCER_ID = "inventory-eu-1"
EVENTS_BEFORE_RESTART = 500
EVENTS_AFTER_RESTART = 300


def deliver(consumer, messages) -> list[str]:
    return [consumer.receive(message) for message in messages]


def restart_scenario(use_registry: bool):
    """500 events, a restart, then 300 more events from the new process."""
    registry = EpochRegistry()
    first_epoch = registry.next_epoch(PRODUCER_ID) if use_registry else 0
    first = Producer(PRODUCER_ID, first_epoch)
    before = [first.send(f"stock-{index}") for index in range(EVENTS_BEFORE_RESTART)]
    second_epoch = registry.next_epoch(PRODUCER_ID) if use_registry else 0
    second = Producer(PRODUCER_ID, second_epoch)
    after = [second.send(f"stock-after-{index}") for index in range(EVENTS_AFTER_RESTART)]
    return first, before, after


class ReproduceProblem(unittest.TestCase):
    def test_every_event_after_a_restart_is_dropped_as_duplicate(self):
        _, before, after = restart_scenario(use_registry=False)
        consumer = NaiveDedupConsumer()
        deliver(consumer, before)
        results = deliver(consumer, after)
        self.assertEqual(results.count(DUPLICATE), EVENTS_AFTER_RESTART)
        self.assertEqual(len(consumer.applied), EVENTS_BEFORE_RESTART)

    def test_events_resume_only_after_passing_the_old_high_water_mark(self):
        consumer = NaiveDedupConsumer()
        deliver(consumer, restart_scenario(use_registry=False)[1])
        restarted = Producer(PRODUCER_ID, 0)
        results = deliver(consumer, [restarted.send(f"e{index}") for index in range(501)])
        self.assertEqual(results.index(ACCEPTED), 500)


class FixDedupConsumer(unittest.TestCase):
    def test_events_after_a_restart_are_applied(self):
        _, before, after = restart_scenario(use_registry=True)
        consumer = DedupConsumer()
        deliver(consumer, before)
        self.assertEqual(deliver(consumer, after), [ACCEPTED] * EVENTS_AFTER_RESTART)
        self.assertEqual(len(consumer.applied), EVENTS_BEFORE_RESTART + EVENTS_AFTER_RESTART)

    def test_redelivered_message_is_still_deduplicated(self):
        _, before, _ = restart_scenario(use_registry=True)
        consumer = DedupConsumer()
        deliver(consumer, before)
        self.assertEqual(consumer.receive(before[42]), DUPLICATE)
        self.assertEqual(consumer.receive(before[-1]), DUPLICATE)

    def test_zombie_from_the_old_epoch_is_rejected(self):
        old_process, before, after = restart_scenario(use_registry=True)
        consumer = DedupConsumer()
        deliver(consumer, before)
        consumer.receive(after[0])
        late_message = old_process.send("stock-from-zombie")
        self.assertEqual(consumer.receive(late_message), STALE_EPOCH)
        self.assertNotIn("stock-from-zombie", consumer.applied)

    def test_producers_are_tracked_independently(self):
        registry = EpochRegistry()
        europe = Producer("inventory-eu-1", registry.next_epoch("inventory-eu-1"))
        america = Producer("inventory-us-1", registry.next_epoch("inventory-us-1"))
        consumer = DedupConsumer()
        results = deliver(consumer, [europe.send("a"), america.send("b"), europe.send("c")])
        self.assertEqual(results, [ACCEPTED, ACCEPTED, ACCEPTED])

    def test_sequence_gap_is_counted(self):
        producer = Producer(PRODUCER_ID, 1)
        first, _lost, third = producer.send("a"), producer.send("b"), producer.send("c")
        consumer = DedupConsumer()
        deliver(consumer, [first, third])
        self.assertEqual(consumer.gaps, 1)

    def test_registry_epochs_strictly_increase(self):
        registry = EpochRegistry()
        epochs = [registry.next_epoch(PRODUCER_ID) for _ in range(3)]
        self.assertEqual(epochs, [1, 2, 3])


if __name__ == "__main__":
    unittest.main()
