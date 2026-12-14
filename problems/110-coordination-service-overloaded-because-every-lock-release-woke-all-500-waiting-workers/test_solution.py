import unittest

from solution import (CoordinationStore, LockClient, NaiveHerdLockClient,
                      PredecessorWatchLockClient, run_lock_round)

WORKERS = 500


class AcquisitionLog:
    """Records which clients got the lock, without releasing it automatically."""

    def __init__(self) -> None:
        self.acquired: list[LockClient] = []

    def __call__(self, client: LockClient) -> None:
        self.acquired.append(client)


def queue_of_three(client_class: type[LockClient], store: CoordinationStore,
                   log: AcquisitionLog) -> list[LockClient]:
    """Three clients request the lock in order; the first one holds it."""
    clients = [client_class(store, log) for _ in range(3)]
    for client in clients:
        client.request()
    store.run_until_idle()
    return clients


class VanishingPredecessorStore(CoordinationStore):
    """Simulates the predecessor's session expiring between the read and the watch."""

    def watch_node(self, name: str, callback) -> bool:
        self.delete(name)
        return False


class ReproduceProblem(unittest.TestCase):
    def test_500_waiters_cause_124750_notifications(self):
        store, _order = run_lock_round(NaiveHerdLockClient, WORKERS)
        self.assertEqual(store.notifications_sent, 124_750)

    def test_500_waiters_cause_125250_list_reads(self):
        store, _order = run_lock_round(NaiveHerdLockClient, WORKERS)
        self.assertEqual(store.list_reads, 125_250)

    def test_one_release_wakes_every_remaining_waiter(self):
        store, log = CoordinationStore(), AcquisitionLog()
        clients = queue_of_three(NaiveHerdLockClient, store, log)
        sent_before = store.notifications_sent
        clients[0].release()
        self.assertEqual(store.notifications_sent - sent_before, 2)

    def test_herd_recipe_is_correct_just_expensive(self):
        _store, order = run_lock_round(NaiveHerdLockClient, 50)
        self.assertEqual(order, list(range(50)))


class FixWatchOnlyThePredecessor(unittest.TestCase):
    def test_500_waiters_cause_only_499_notifications(self):
        store, _order = run_lock_round(PredecessorWatchLockClient, WORKERS)
        self.assertEqual(store.notifications_sent, WORKERS - 1)

    def test_each_worker_reads_the_list_at_most_twice(self):
        store, _order = run_lock_round(PredecessorWatchLockClient, WORKERS)
        self.assertEqual(store.list_reads, 2 * WORKERS - 1)

    def test_lock_is_granted_in_request_order_one_at_a_time(self):
        _store, order = run_lock_round(PredecessorWatchLockClient, WORKERS)
        self.assertEqual(order, list(range(WORKERS)))

    def test_one_release_wakes_only_the_next_waiter(self):
        store, log = CoordinationStore(), AcquisitionLog()
        clients = queue_of_three(PredecessorWatchLockClient, store, log)
        sent_before = store.notifications_sent
        clients[0].release()
        self.assertEqual(store.notifications_sent - sent_before, 1)
        store.run_until_idle()
        self.assertEqual(log.acquired, [clients[0], clients[1]])


class PredecessorLeavesEarly(unittest.TestCase):
    def test_waiter_whose_predecessor_expires_does_not_take_the_lock_early(self):
        store, log = CoordinationStore(), AcquisitionLog()
        holder, middle, last = queue_of_three(PredecessorWatchLockClient, store, log)
        middle.release()                      # middle's session expired while waiting
        store.run_until_idle()
        self.assertFalse(last.holding)
        self.assertTrue(holder.holding)

    def test_waiter_moves_up_after_predecessor_expires_and_holder_releases(self):
        store, log = CoordinationStore(), AcquisitionLog()
        holder, middle, last = queue_of_three(PredecessorWatchLockClient, store, log)
        middle.release()
        store.run_until_idle()
        holder.release()
        store.run_until_idle()
        self.assertTrue(last.holding)

    def test_predecessor_gone_before_the_watch_is_set_triggers_a_recheck(self):
        store, log = VanishingPredecessorStore(), AcquisitionLog()
        first = PredecessorWatchLockClient(store, log)
        first.request()
        second = PredecessorWatchLockClient(store, log)
        second.request()                      # its predecessor vanishes mid-check
        self.assertTrue(second.holding)

    def test_stale_notification_after_release_does_nothing(self):
        store, log = CoordinationStore(), AcquisitionLog()
        client = PredecessorWatchLockClient(store, log)
        client.request()
        client.release()
        client.check_turn()
        self.assertEqual(log.acquired, [client])


if __name__ == "__main__":
    unittest.main()
