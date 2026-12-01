import random
import threading
import unittest

from solution import (LOCK_KEY, FakeClock, NaiveLock, OwnedLock, SharedStore,
                      simulate_invoice_night)

TTL = 30.0


def make_store():
    clock = FakeClock()
    return clock, SharedStore(clock)


def owned(store, seed=1):
    return OwnedLock(store, LOCK_KEY, TTL, random.Random(seed))


class ReproduceProblem(unittest.TestCase):
    def test_paused_worker_deletes_the_next_holders_lock(self):
        clock, store = make_store()
        worker_a = NaiveLock(store, LOCK_KEY, TTL)
        worker_b = NaiveLock(store, LOCK_KEY, TTL)
        self.assertTrue(worker_a.acquire())
        clock.advance(TTL + 1)              # A is stuck in a GC pause
        self.assertTrue(worker_b.acquire())
        worker_a.release()                  # A wakes up and "releases"
        self.assertIsNone(store.get(LOCK_KEY))

    def test_third_worker_gets_in_while_second_is_still_running(self):
        self.assertEqual(simulate_invoice_night(use_owned_lock=False), ["A", "B", "C"])


class FixOwnerTokenRelease(unittest.TestCase):
    def test_stale_release_leaves_the_new_holders_lock_alone(self):
        clock, store = make_store()
        worker_a, worker_b = owned(store, seed=1), owned(store, seed=2)
        worker_a.acquire()
        clock.advance(TTL + 1)
        worker_b.acquire()
        self.assertFalse(worker_a.release())
        self.assertEqual(store.get(LOCK_KEY), worker_b.token)

    def test_third_worker_is_kept_out(self):
        self.assertEqual(simulate_invoice_night(use_owned_lock=True), ["A", "B"])

    def test_owner_can_release_and_lock_becomes_free(self):
        _, store = make_store()
        worker = owned(store)
        worker.acquire()
        self.assertTrue(worker.release())
        self.assertIsNone(store.get(LOCK_KEY))
        self.assertTrue(owned(store, seed=9).acquire())

    def test_second_acquire_fails_while_lock_is_held(self):
        _, store = make_store()
        owned(store, seed=1).acquire()
        self.assertFalse(owned(store, seed=2).acquire())

    def test_each_acquire_gets_a_different_token(self):
        _, store = make_store()
        worker = owned(store)
        worker.acquire()
        first = worker.token
        worker.release()
        worker.acquire()
        self.assertNotEqual(first, worker.token)

    def test_double_release_returns_false_the_second_time(self):
        _, store = make_store()
        worker = owned(store)
        worker.acquire()
        self.assertTrue(worker.release())
        self.assertFalse(worker.release())

    def test_release_without_acquire_returns_false(self):
        _, store = make_store()
        self.assertFalse(owned(store).release())

    def test_owner_can_extend_before_expiry(self):
        clock, store = make_store()
        worker = owned(store)
        worker.acquire()
        clock.advance(TTL - 1)
        self.assertTrue(worker.extend(TTL))
        clock.advance(TTL - 1)              # would have expired without the extend
        self.assertEqual(store.get(LOCK_KEY), worker.token)

    def test_stale_owner_cannot_extend_someone_elses_lock(self):
        clock, store = make_store()
        worker_a, worker_b = owned(store, seed=1), owned(store, seed=2)
        worker_a.acquire()
        clock.advance(TTL + 1)
        worker_b.acquire()
        self.assertFalse(worker_a.extend(TTL))
        clock.advance(TTL)                  # B's lock still expires on B's schedule
        self.assertIsNone(store.get(LOCK_KEY))

    def test_extend_after_expiry_fails(self):
        clock, store = make_store()
        worker = owned(store)
        worker.acquire()
        clock.advance(TTL)
        self.assertFalse(worker.extend(TTL))

    def test_concurrent_acquires_have_exactly_one_winner(self):
        _, store = make_store()
        workers = [owned(store, seed=index) for index in range(20)]
        results = []
        threads = [threading.Thread(target=lambda w=w: results.append(w.acquire()))
                   for w in workers]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(results.count(True), 1)

    def test_invalid_ttl_is_rejected(self):
        _, store = make_store()
        for bad in (0, -5, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                OwnedLock(store, LOCK_KEY, bad, random.Random(1))
        with self.assertRaises(TypeError):
            OwnedLock(store, LOCK_KEY, "30", random.Random(1))

    def test_empty_key_is_rejected(self):
        _, store = make_store()
        with self.assertRaises(ValueError):
            OwnedLock(store, "", TTL, random.Random(1))


if __name__ == "__main__":
    unittest.main()
