import unittest

from solution import (LEASE_TTL_SECONDS, NAIVE_TTL_SECONDS, EjectingClient, RoundRobinClient,
                      lease_setup, naive_setup, run_traffic)

ADDRESSES = [f"10.0.0.{number}:8080" for number in range(1, 11)]
CRASHED = ADDRESSES[:3]
REQUESTS_PER_SECOND = 10
# Three instances crash 5 seconds after a heartbeat; we watch the hour after that.
CRASH_AT = 605
ONE_HOUR = 60 * 60


def failures_in_the_hour_after_crash(setup, client):
    """Failed calls in the hour after 3 of 10 instances crash without a shutdown hook."""
    fleet = setup()
    fleet.start(ADDRESSES, now=0)
    run_traffic(fleet, client, 0, CRASH_AT, REQUESTS_PER_SECOND)
    before = client.failures
    for address in CRASHED:
        fleet.crash(address)
    run_traffic(fleet, client, CRASH_AT, ONE_HOUR, REQUESTS_PER_SECOND)
    return client.failures - before, fleet


class ReproduceProblem(unittest.TestCase):
    def test_three_in_ten_calls_fail_for_the_whole_hour_after_a_crash(self):
        failures, _ = failures_in_the_hour_after_crash(naive_setup, RoundRobinClient())
        self.assertEqual(failures, 10_800)  # 30% of 36,000 calls

    def test_crashed_instances_stay_registered_until_the_24_hour_ttl(self):
        _, fleet = failures_in_the_hour_after_crash(naive_setup, RoundRobinClient())
        self.assertEqual(len(fleet.registry.live_addresses(CRASH_AT + ONE_HOUR)), 10)
        self.assertEqual(len(fleet.registry.live_addresses(NAIVE_TTL_SECONDS - 1)), 10)
        self.assertEqual(len(fleet.registry.live_addresses(NAIVE_TTL_SECONDS)), 0)

    def test_a_clean_shutdown_is_removed_at_once(self):
        fleet = naive_setup()
        fleet.start(ADDRESSES, now=0)
        fleet.shut_down_cleanly(ADDRESSES[0])
        self.assertNotIn(ADDRESSES[0], fleet.registry.live_addresses(1))


class FixHeartbeatLease(unittest.TestCase):
    def test_crashed_instances_disappear_when_their_lease_expires(self):
        fleet = lease_setup()
        fleet.start(ADDRESSES, now=0)
        run_traffic(fleet, RoundRobinClient(), 0, CRASH_AT, REQUESTS_PER_SECOND)
        for address in CRASHED:
            fleet.crash(address)
        # Keep the live instances heartbeating while the crashed ones are silent.
        run_traffic(fleet, RoundRobinClient(), CRASH_AT, LEASE_TTL_SECONDS, REQUESTS_PER_SECOND)
        last_heartbeat = 600
        self.assertEqual(len(fleet.registry.live_addresses(last_heartbeat + LEASE_TTL_SECONDS - 1)), 10)
        self.assertEqual(fleet.registry.live_addresses(last_heartbeat + LEASE_TTL_SECONDS),
                         sorted(ADDRESSES[3:]))

    def test_failures_stop_after_25_seconds(self):
        failures, _ = failures_in_the_hour_after_crash(lease_setup, RoundRobinClient())
        self.assertEqual(failures, 75)  # 3 per second until the lease runs out

    def test_live_instances_keep_their_lease_indefinitely(self):
        fleet = lease_setup()
        fleet.start(ADDRESSES, now=0)
        run_traffic(fleet, RoundRobinClient(), 0, 10 * ONE_HOUR, 1)
        self.assertEqual(len(fleet.registry.live_addresses(10 * ONE_HOUR)), 10)


class FixClientOutlierEjection(unittest.TestCase):
    def test_ejection_alone_cuts_failures_but_keeps_probing_dead_hosts(self):
        failures, _ = failures_in_the_hour_after_crash(naive_setup, EjectingClient())
        self.assertEqual(failures, 366)

    def test_lease_plus_ejection_fails_three_calls_per_crashed_instance(self):
        failures, _ = failures_in_the_hour_after_crash(lease_setup, EjectingClient())
        self.assertEqual(failures, 9)

    def test_client_never_ejects_every_address(self):
        client = EjectingClient()
        only = ["10.0.0.1:8080"]
        for now in range(5):
            client.record(only[0], succeeded=False, now=now)
        self.assertEqual(client.pick(only, now=5), only[0])


if __name__ == "__main__":
    unittest.main()
