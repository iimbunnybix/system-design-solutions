import unittest

from solution import (DELAYED_REPLICA_LAG_SECONDS, LOG_RETENTION_SECONDS, PUT, FakeClock,
                      Primary, Replica, changes_after_transaction, naive_replicas,
                      restore_before_transaction, take_snapshot)

CUSTOMER_COUNT = 100
MINUTE = 60


def primary_with_customers(clock):
    """A primary with a snapshot taken before 100 customers signed up one a minute."""
    primary = Primary(clock)
    snapshot = take_snapshot(primary)
    for number in range(CUSTOMER_COUNT):
        primary.commit(f"signup-{number}", [(PUT, f"customer-{number}", "active")])
        clock.advance(MINUTE)
    return primary, snapshot


class ReproduceProblem(unittest.TestCase):
    def test_bad_delete_reaches_every_replica_within_seconds(self):
        clock = FakeClock()
        primary, _ = primary_with_customers(clock)
        replicas = naive_replicas()
        primary.delete_all("bad-migration")
        clock.advance(1)
        for replica in replicas:
            replica.catch_up(primary.log, clock.now)
            self.assertEqual(replica.rows, {})


class FixDelayedReplica(unittest.TestCase):
    def test_delayed_replica_still_has_the_rows_when_the_mistake_is_noticed(self):
        clock = FakeClock()
        primary, _ = primary_with_customers(clock)
        delayed = Replica(lag_seconds=DELAYED_REPLICA_LAG_SECONDS)
        primary.delete_all("bad-migration")
        # Ten minutes later someone notices and pauses the delayed replica.
        clock.advance(10 * MINUTE)
        delayed.catch_up(primary.log, clock.now)
        delayed.pause()
        clock.advance(2 * DELAYED_REPLICA_LAG_SECONDS)
        delayed.catch_up(primary.log, clock.now)
        # It applied signups up to minute 50 and none of the deletes.
        self.assertEqual(len(delayed.rows), 51)

    def test_paused_replica_rolls_forward_to_just_before_the_delete(self):
        clock = FakeClock()
        primary, _ = primary_with_customers(clock)
        delayed = Replica(lag_seconds=DELAYED_REPLICA_LAG_SECONDS)
        primary.delete_all("bad-migration")
        clock.advance(10 * MINUTE)
        delayed.catch_up(primary.log, clock.now)
        delayed.pause()
        delayed.roll_forward_until(primary.log, "bad-migration")
        self.assertEqual(len(delayed.rows), CUSTOMER_COUNT)

    def test_delayed_replica_is_behind_by_exactly_its_lag(self):
        clock = FakeClock()
        primary, _ = primary_with_customers(clock)
        delayed = Replica(lag_seconds=30 * MINUTE)
        delayed.catch_up(primary.log, clock.now)
        # Signups at minutes 0..70 are old enough (signups ran minutes 0..99).
        self.assertEqual(len(delayed.rows), 71)

    def test_unpaused_delayed_replica_eventually_applies_the_delete(self):
        clock = FakeClock()
        primary, _ = primary_with_customers(clock)
        delayed = Replica(lag_seconds=DELAYED_REPLICA_LAG_SECONDS)
        primary.delete_all("bad-migration")
        clock.advance(DELAYED_REPLICA_LAG_SECONDS)
        delayed.catch_up(primary.log, clock.now)
        self.assertEqual(delayed.rows, {})


class FixPointInTimeRecovery(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.primary, self.snapshot = primary_with_customers(self.clock)
        self.primary.delete_all("bad-migration")
        self.primary.commit("signup-late", [(PUT, "customer-late", "active")])

    def test_restore_brings_back_every_row_deleted_by_the_bad_transaction(self):
        rows = restore_before_transaction(self.snapshot, self.primary.log, "bad-migration")
        self.assertEqual(len(rows), CUSTOMER_COUNT)
        self.assertEqual(rows["customer-0"], "active")

    def test_writes_after_the_bad_transaction_are_listed_for_review(self):
        later = changes_after_transaction(self.primary.log, "bad-migration")
        self.assertEqual([entry.key for entry in later], ["customer-late"])

    def test_unknown_transaction_is_an_error(self):
        with self.assertRaises(LookupError):
            restore_before_transaction(self.snapshot, self.primary.log, "no-such-txn")

    def test_restore_fails_loudly_when_the_log_no_longer_reaches_the_snapshot(self):
        self.clock.advance(LOG_RETENTION_SECONDS - 30 * MINUTE)
        self.primary.expire_old_log()
        with self.assertRaises(LookupError):
            restore_before_transaction(self.snapshot, self.primary.log, "bad-migration")

    def test_newer_snapshot_gives_the_same_result(self):
        clock = FakeClock()
        primary, _ = primary_with_customers(clock)
        snapshot = take_snapshot(primary)
        primary.delete_all("bad-migration")
        rows = restore_before_transaction(snapshot, primary.log, "bad-migration")
        self.assertEqual(len(rows), CUSTOMER_COUNT)


if __name__ == "__main__":
    unittest.main()
