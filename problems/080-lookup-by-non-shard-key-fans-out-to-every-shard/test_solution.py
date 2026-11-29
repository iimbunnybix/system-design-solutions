import unittest

from solution import (FAST_CALL_MS, SLOW_CALL_MS, ShardedUserStore, User, find_by_email,
                      naive_find_by_email, percentile)

SHARD_COUNT = 64
USER_COUNT = 2_000
LOGINS = 5_000
SEED = 3


def populated_store() -> ShardedUserStore:
    store = ShardedUserStore(SHARD_COUNT, SEED)
    for user_id in range(1, USER_COUNT + 1):
        store.add_user(User(user_id, f"user{user_id}@example.com"))
    return store


def login_latencies(lookup) -> tuple[list[float], ShardedUserStore]:
    store = populated_store()
    latencies = []
    for login_number in range(LOGINS):
        email = f"user{login_number % USER_COUNT + 1}@example.com"
        user, elapsed_ms = lookup(store, email)
        assert user is not None
        latencies.append(elapsed_ms)
    return latencies, store


def total_calls(store: ShardedUserStore) -> int:
    return sum(shard.calls for shard in store.user_shards + store.index_shards)


class ReproduceProblem(unittest.TestCase):
    def test_every_lookup_calls_every_shard(self):
        latencies, store = login_latencies(naive_find_by_email)
        self.assertEqual(total_calls(store), LOGINS * SHARD_COUNT)

    def test_rare_slow_shard_makes_nearly_half_of_logins_slow(self):
        latencies, store = login_latencies(naive_find_by_email)
        slow_share = sum(1 for value in latencies if value == SLOW_CALL_MS) / LOGINS
        # 1 - 0.99**64 is about 47%.
        self.assertGreater(slow_share, 0.40)
        self.assertEqual(percentile(latencies, 0.75), SLOW_CALL_MS)


class FixGlobalSecondaryIndex(unittest.TestCase):
    def test_each_lookup_makes_two_calls(self):
        latencies, store = login_latencies(find_by_email)
        self.assertEqual(total_calls(store), LOGINS * 2)

    def test_median_login_is_two_fast_calls(self):
        latencies, store = login_latencies(find_by_email)
        self.assertEqual(percentile(latencies, 0.50), 2 * FAST_CALL_MS)

    def test_slow_logins_are_rare(self):
        latencies, store = login_latencies(find_by_email)
        slow_share = sum(1 for value in latencies if value > 2 * FAST_CALL_MS) / LOGINS
        self.assertLess(slow_share, 0.04)

    def test_email_lookup_is_case_insensitive(self):
        store = populated_store()
        user, _ = find_by_email(store, "USER7@Example.com")
        self.assertEqual(user.user_id, 7)

    def test_unknown_email_returns_none_after_one_call(self):
        store = populated_store()
        user, _ = find_by_email(store, "nobody@example.com")
        self.assertIsNone(user)
        self.assertEqual(total_calls(store), 1)

    def test_stale_index_entry_does_not_return_the_wrong_user(self):
        store = populated_store()
        # Email changed on the user row, but the old index entry is still there.
        store.user_shard_for(5).rows[5] = User(5, "renamed@example.com")
        user, _ = find_by_email(store, "user5@example.com")
        self.assertIsNone(user)


if __name__ == "__main__":
    unittest.main()
