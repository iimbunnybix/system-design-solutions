import unittest

from solution import (BATCH_SIZE, Broker, CrashPlan, Inbox, handle_batch, naive_handle_batch,
                      publish_notifications, run_subscriber, SubscriberCrashed)

NOTIFICATION_COUNT = 1_000
# The subscriber dies after writing 370 notifications: 20 into its 8th batch.
CRASH_AFTER_WRITES = 7 * BATCH_SIZE + 20


def run(handler, crash_after_writes=CRASH_AFTER_WRITES):
    broker = Broker()
    inbox = Inbox()
    publish_notifications(broker, NOTIFICATION_COUNT)
    crashes = run_subscriber(broker, inbox, handler, crash_after_writes)
    return broker, inbox, crashes


class ReproduceProblem(unittest.TestCase):
    def test_a_crash_loses_the_rest_of_the_acknowledged_batch(self):
        _, inbox, crashes = run(naive_handle_batch)
        self.assertEqual(crashes, 1)
        self.assertEqual(inbox.count(), NOTIFICATION_COUNT - 30)

    def test_the_broker_has_nothing_left_to_redeliver(self):
        broker, _, _ = run(naive_handle_batch)
        self.assertEqual(broker.redelivered, 0)

    def test_without_a_crash_the_naive_subscriber_looks_fine(self):
        _, inbox, _ = run(naive_handle_batch, crash_after_writes=None)
        self.assertEqual(inbox.count(), NOTIFICATION_COUNT)


class FixAckAfterDurableWrite(unittest.TestCase):
    def test_every_notification_reaches_the_inbox_despite_the_crash(self):
        _, inbox, crashes = run(handle_batch)
        self.assertEqual(crashes, 1)
        self.assertEqual(inbox.count(), NOTIFICATION_COUNT)

    def test_unacked_messages_are_redelivered_after_the_crash(self):
        broker, _, _ = run(handle_batch)
        # 30 never processed, plus the one written just before the crash but not acked.
        self.assertEqual(broker.redelivered, 31)

    def test_a_redelivered_notification_is_stored_once(self):
        _, inbox, _ = run(handle_batch)
        self.assertEqual(inbox.write_attempts, NOTIFICATION_COUNT + 1)
        self.assertEqual(inbox.count(), NOTIFICATION_COUNT)

    def test_a_message_stays_in_flight_until_its_write_succeeded(self):
        broker = Broker()
        inbox = Inbox()
        publish_notifications(broker, 3)
        with self.assertRaises(SubscriberCrashed):
            handle_batch(broker, inbox, CrashPlan(after_writes=1))
        self.assertEqual(sorted(broker.in_flight), ["n-0", "n-1", "n-2"])

    def test_nothing_is_left_in_flight_after_a_clean_run(self):
        broker, _, _ = run(handle_batch)
        self.assertEqual(broker.in_flight, {})
        self.assertEqual(len(broker.queue), 0)


if __name__ == "__main__":
    unittest.main()
