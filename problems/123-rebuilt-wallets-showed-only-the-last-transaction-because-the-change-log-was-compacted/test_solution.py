import random
import unittest

from solution import (
    Cleanup,
    NaiveWalletWriter,
    Topic,
    WalletWriter,
    WrongCleanupPolicy,
    rebuild_from_changes,
    rebuild_from_current_values,
)

SEED = 5
WALLET_COUNT = 1_000
CHANGES_PER_WALLET = 20


def make_changes() -> list[tuple[str, int]]:
    """Seeded deposits and payments in mixed order."""
    generator = random.Random(SEED)
    changes = []
    for _ in range(CHANGES_PER_WALLET):
        for number in range(WALLET_COUNT):
            changes.append((f"wallet-{number}", generator.randint(-2_000, 5_000)))
    return changes


def true_balances(changes: list[tuple[str, int]]) -> dict[str, int]:
    """The balances computed directly from the input."""
    balances: dict[str, int] = {}
    for wallet_id, cents in changes:
        balances[wallet_id] = balances.get(wallet_id, 0) + cents
    return balances


def make_writer() -> WalletWriter:
    return WalletWriter(history=Topic(Cleanup.KEEP_ALL), balances=Topic(Cleanup.COMPACT))


class ReproduceProblem(unittest.TestCase):
    def test_balance_becomes_the_last_transaction(self):
        writer = NaiveWalletWriter()
        writer.record("asha", 10_000)
        writer.record("asha", 5_000)
        writer.record("asha", -300)
        self.assertEqual(rebuild_from_changes(writer.topic), {"asha": 14_700})
        writer.topic.run_cleanup()
        self.assertEqual(rebuild_from_changes(writer.topic), {"asha": -300})

    def test_every_rebuilt_wallet_is_wrong_after_cleanup(self):
        changes = make_changes()
        writer = NaiveWalletWriter()
        for wallet_id, cents in changes:
            writer.record(wallet_id, cents)
        writer.topic.run_cleanup()
        rebuilt = rebuild_from_changes(writer.topic)
        correct = true_balances(changes)
        wrong_wallets = [wallet for wallet in correct if rebuilt[wallet] != correct[wallet]]
        self.assertEqual(len(writer.topic.messages), 1_000)
        self.assertEqual(len(wrong_wallets), 1_000)


class FixSeparatesChangesFromCurrentValues(unittest.TestCase):
    def setUp(self):
        self.changes = make_changes()
        self.writer = make_writer()
        for wallet_id, cents in self.changes:
            self.writer.record(wallet_id, cents)
        self.writer.history.run_cleanup()
        self.writer.balances.run_cleanup()

    def test_history_keeps_every_change_and_rebuilds_correctly(self):
        self.assertEqual(len(self.writer.history.messages), 20_000)
        self.assertEqual(rebuild_from_changes(self.writer.history), true_balances(self.changes))

    def test_compacted_balances_are_small_and_correct(self):
        self.assertEqual(len(self.writer.balances.messages), 1_000)
        self.assertEqual(rebuild_from_current_values(self.writer.balances), true_balances(self.changes))

    def test_restarted_writer_continues_from_the_compacted_balances(self):
        restarted = WalletWriter(self.writer.history, self.writer.balances)
        restarted.record("wallet-0", 100)
        expected = true_balances(self.changes)["wallet-0"] + 100
        self.assertEqual(rebuild_from_current_values(restarted.balances)["wallet-0"], expected)


class FixRefusesTheWrongTopic(unittest.TestCase):
    def test_changes_cannot_go_into_a_compacted_topic(self):
        with self.assertRaises(WrongCleanupPolicy):
            WalletWriter(history=Topic(Cleanup.COMPACT), balances=Topic(Cleanup.COMPACT))

    def test_balances_may_go_into_a_topic_that_keeps_everything(self):
        writer = WalletWriter(history=Topic(Cleanup.KEEP_ALL), balances=Topic(Cleanup.KEEP_ALL))
        writer.record("asha", 500)
        writer.record("asha", -200)
        self.assertEqual(rebuild_from_current_values(writer.balances), {"asha": 300})


if __name__ == "__main__":
    unittest.main()
