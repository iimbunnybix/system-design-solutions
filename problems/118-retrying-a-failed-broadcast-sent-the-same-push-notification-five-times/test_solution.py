import unittest

from solution import (DeliveryLog, FlakyPushProvider, ProviderError, delivery_summary,
                      run_job, run_naive_job, send_campaign_pass)

RECIPIENTS = [f"device-{index}" for index in range(10_000)]
CAMPAIGN = "spring-sale"
FAIL_EVERY = 3000


class ReproduceProblem(unittest.TestCase):
    def test_job_never_gets_past_the_first_failure_point(self):
        provider = FlakyPushProvider(FAIL_EVERY)
        finished = run_naive_job(RECIPIENTS, provider)
        self.assertFalse(finished)
        self.assertEqual(delivery_summary(RECIPIENTS, provider),
                         {"none": 7001, "one": 0, "duplicates": 2999})

    def test_first_users_get_five_copies(self):
        provider = FlakyPushProvider(FAIL_EVERY)
        run_naive_job(RECIPIENTS, provider)
        self.assertEqual(provider.received["device-0"], 5)


class FixPerRecipientProgress(unittest.TestCase):
    def test_every_recipient_gets_exactly_one_copy(self):
        provider = FlakyPushProvider(FAIL_EVERY)
        still_failing = run_job(CAMPAIGN, RECIPIENTS, provider, DeliveryLog())
        self.assertEqual(still_failing, [])
        self.assertEqual(delivery_summary(RECIPIENTS, provider),
                         {"none": 0, "one": 10_000, "duplicates": 0})

    def test_retry_pass_only_contacts_failed_recipients(self):
        provider = FlakyPushProvider(FAIL_EVERY)
        log = DeliveryLog()
        failed = send_campaign_pass(CAMPAIGN, RECIPIENTS, provider, log)
        self.assertEqual(len(failed), 3)
        calls_before_retry = provider.calls
        send_campaign_pass(CAMPAIGN, failed, provider, log)
        self.assertEqual(provider.calls - calls_before_retry, 3)

    def test_rerunning_a_finished_job_sends_nothing(self):
        provider = FlakyPushProvider(FAIL_EVERY)
        log = DeliveryLog()
        run_job(CAMPAIGN, RECIPIENTS, provider, log)
        calls_after_first_run = provider.calls
        run_job(CAMPAIGN, RECIPIENTS, provider, log)
        self.assertEqual(provider.calls, calls_after_first_run)

    def test_send_that_succeeded_before_a_crash_is_not_shown_twice(self):
        provider = FlakyPushProvider(FAIL_EVERY)
        # The send reached the phone, then the worker died before writing the log.
        provider.send("device-7", idempotency_key=f"{CAMPAIGN}:device-7")
        run_job(CAMPAIGN, ["device-7"], provider, DeliveryLog())
        self.assertEqual(provider.received["device-7"], 1)

    def test_a_new_campaign_reaches_users_again(self):
        provider = FlakyPushProvider(FAIL_EVERY)
        log = DeliveryLog()
        run_job(CAMPAIGN, ["device-1"], provider, log)
        run_job("summer-sale", ["device-1"], provider, log)
        self.assertEqual(provider.received["device-1"], 2)

    def test_recipient_failing_every_attempt_is_returned_for_follow_up(self):
        provider = FlakyPushProvider(fail_every=1)
        still_failing = run_job(CAMPAIGN, ["device-1", "device-2"], provider, DeliveryLog())
        self.assertEqual(still_failing, ["device-1", "device-2"])


class FakeProvider(unittest.TestCase):
    def test_every_nth_call_fails(self):
        provider = FlakyPushProvider(fail_every=2)
        provider.send("a")
        with self.assertRaises(ProviderError):
            provider.send("b")


if __name__ == "__main__":
    unittest.main()
