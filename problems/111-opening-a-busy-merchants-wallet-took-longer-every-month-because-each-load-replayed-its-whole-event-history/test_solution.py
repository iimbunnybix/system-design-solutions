import random
import unittest

from solution import (SNAPSHOT_INTERVAL, STATE_RULES_VERSION, ConcurrentAppend, Event, EventStore,
                      Snapshot, WalletRepository, WalletState, naive_load)

WALLET = "merchant-42"
BUSY_HISTORY = 200_000


def store_with_history(event_count: int) -> EventStore:
    """A wallet with random deposits and withdrawals, written before snapshots existed."""
    rng = random.Random(3)
    store = EventStore()
    for sequence in range(1, event_count + 1):
        kind = rng.choice(["deposit", "withdrawal"])
        store.append(WALLET, Event(sequence, kind, rng.randint(1, 10_000)))
    return store


def events_read_by_load(repository: WalletRepository) -> int:
    """How many events one load of the wallet reads."""
    before = repository.store.events_read
    repository.load(WALLET)
    return repository.store.events_read - before


class ReproduceProblem(unittest.TestCase):
    def test_every_load_reads_the_whole_history(self):
        store = store_with_history(BUSY_HISTORY)
        naive_load(store, WALLET)
        naive_load(store, WALLET)
        self.assertEqual(store.events_read, 2 * BUSY_HISTORY)


class FixSnapshots(unittest.TestCase):
    def test_only_the_first_load_reads_the_whole_history(self):
        repository = WalletRepository(store_with_history(BUSY_HISTORY))
        self.assertEqual(events_read_by_load(repository), BUSY_HISTORY)
        self.assertEqual(events_read_by_load(repository), 0)

    def test_a_load_never_reads_more_than_one_interval_of_events(self):
        repository = WalletRepository(EventStore())
        most_events_read = 0
        for _ in range(3 * SNAPSHOT_INTERVAL):
            repository.record(WALLET, "deposit", 100)
            most_events_read = max(most_events_read, events_read_by_load(repository))
        self.assertEqual(most_events_read, SNAPSHOT_INTERVAL - 1)

    def test_state_equals_a_full_replay_after_every_event(self):
        rng = random.Random(5)
        repository = WalletRepository(EventStore())
        for _ in range(SNAPSHOT_INTERVAL + 50):
            kind = rng.choice(["deposit", "withdrawal"])
            state = repository.record(WALLET, kind, rng.randint(1, 500))
            self.assertEqual(state, naive_load(repository.store, WALLET))

    def test_unknown_wallet_is_empty(self):
        self.assertEqual(WalletRepository(EventStore()).load("new"), WalletState(0, 0))


class FixSnapshotsAreOnlyAShortcut(unittest.TestCase):
    def test_lost_snapshots_do_not_change_the_balance(self):
        repository = WalletRepository(store_with_history(2_000))
        balance_before = repository.load(WALLET)
        repository.snapshots.clear()
        self.assertEqual(repository.load(WALLET), balance_before)

    def test_snapshot_made_by_older_rules_is_ignored_and_replaced(self):
        store = store_with_history(2_000)
        wrong_state = WalletState(balance_cents=999_999_999, last_sequence=2_000)
        repository = WalletRepository(store, {WALLET: Snapshot(wrong_state, STATE_RULES_VERSION - 1)})
        self.assertEqual(repository.load(WALLET), naive_load(store, WALLET))
        self.assertEqual(repository.snapshots[WALLET].rules_version, STATE_RULES_VERSION)

    def test_second_writer_with_the_same_sequence_is_refused(self):
        store = store_with_history(10)
        with self.assertRaises(ConcurrentAppend):
            store.append(WALLET, Event(10, "withdrawal", 500))

    def test_invalid_event_is_not_stored(self):
        repository = WalletRepository(store_with_history(10))
        with self.assertRaises(ValueError):
            repository.record(WALLET, "refnud", 500)
        self.assertEqual(len(repository.store.events[WALLET]), 10)


if __name__ == "__main__":
    unittest.main()
