import unittest

from solution import (DEDUP_WINDOW_SECONDS, DedupWindow, Message, Producer, TopUp, Wallets,
                      consume, encode, naive_consume, sequential_keys)

TWENTY_EUROS = TopUp("wallet-7", 2_000)


def run_naive(messages_with_times: list[tuple[Message, float]]) -> Wallets:
    dedup, wallets = DedupWindow(), Wallets()
    for message, now in messages_with_times:
        naive_consume(message, now, dedup, wallets)
    return wallets


def run_fixed(messages_with_times: list[tuple[Message, float]]) -> Wallets:
    dedup, wallets = DedupWindow(), Wallets()
    for message, now in messages_with_times:
        consume(message, now, dedup, wallets)
    return wallets


class ReproduceProblem(unittest.TestCase):
    def test_second_real_top_up_of_the_same_amount_is_dropped(self):
        first = Message(encode(TWENTY_EUROS))
        second = Message(encode(TWENTY_EUROS))
        wallets = run_naive([(first, 0.0), (second, 40.0)])
        self.assertEqual(wallets.balances["wallet-7"], 2_000)

    def test_after_the_window_the_same_amount_is_credited_again(self):
        message = Message(encode(TWENTY_EUROS))
        wallets = run_naive([(message, 0.0), (message, DEDUP_WINDOW_SECONDS + 1.0)])
        self.assertEqual(wallets.balances["wallet-7"], 4_000)


class FixIdempotencyKeys(unittest.TestCase):
    def setUp(self):
        self.producer = Producer(sequential_keys())

    def test_two_real_top_ups_with_identical_content_are_both_credited(self):
        first = self.producer.message_for_action(TWENTY_EUROS)
        second = self.producer.message_for_action(TWENTY_EUROS)
        wallets = run_fixed([(first, 0.0), (second, 40.0)])
        self.assertEqual(wallets.balances["wallet-7"], 4_000)

    def test_a_retried_send_is_still_applied_once(self):
        message = self.producer.message_for_action(TWENTY_EUROS)
        wallets = run_fixed([(message, 0.0), (message, 2.0), (message, 6.0)])
        self.assertEqual(wallets.balances["wallet-7"], 2_000)

    def test_identical_bodies_get_different_keys(self):
        first = self.producer.message_for_action(TWENTY_EUROS)
        second = self.producer.message_for_action(TWENTY_EUROS)
        self.assertEqual(first.body, second.body)
        self.assertNotEqual(first.idempotency_key, second.idempotency_key)

    def test_message_without_a_key_is_rejected(self):
        with self.assertRaises(ValueError):
            consume(Message(encode(TWENTY_EUROS)), 0.0, DedupWindow(), Wallets())

    def test_consume_reports_whether_it_applied_the_message(self):
        dedup, wallets = DedupWindow(), Wallets()
        message = self.producer.message_for_action(TWENTY_EUROS)
        self.assertTrue(consume(message, 0.0, dedup, wallets))
        self.assertFalse(consume(message, 1.0, dedup, wallets))


if __name__ == "__main__":
    unittest.main()
