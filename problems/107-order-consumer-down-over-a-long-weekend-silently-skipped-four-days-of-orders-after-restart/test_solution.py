import unittest

from solution import (RETENTION_HOURS, OffsetOutOfRange, RetainedLog, lag_age_hours,
                      lag_alert_needed, naive_resume, outage, safe_resume)

LONG_WEEKEND_HOURS = 96
SHORT_OUTAGE_HOURS = 48


class ReproduceProblem(unittest.TestCase):
    def test_restart_after_96_hours_processes_nothing(self):
        log, committed, _ = outage(LONG_WEEKEND_HOURS)
        report = naive_resume(log, committed)
        self.assertEqual(report.processed, 0)
        self.assertEqual(report.skipped_but_retained, 4320)

    def test_skip_is_silent(self):
        log, committed, _ = outage(LONG_WEEKEND_HOURS)
        self.assertEqual(naive_resume(log, committed).alerts, [])

    def test_committed_offset_is_out_of_range_after_retention(self):
        log, committed, _ = outage(LONG_WEEKEND_HOURS)
        with self.assertRaises(OffsetOutOfRange):
            log.read_from(committed)


class FixResumeFromEarliest(unittest.TestCase):
    def test_every_retained_order_is_processed(self):
        log, committed, _ = outage(LONG_WEEKEND_HOURS)
        self.assertEqual(safe_resume(log, committed).processed, 4320)

    def test_deleted_orders_are_reported_as_data_loss(self):
        log, committed, _ = outage(LONG_WEEKEND_HOURS)
        report = safe_resume(log, committed)
        self.assertEqual(report.lost_to_retention, 1440)
        self.assertEqual(report.alerts, ["DATA LOSS: offsets 1440..2879 deleted before consumption"])

    def test_outage_shorter_than_retention_loses_nothing(self):
        log, committed, _ = outage(SHORT_OUTAGE_HOURS)
        report = safe_resume(log, committed)
        self.assertEqual((report.processed, report.lost_to_retention), (2880, 0))
        self.assertEqual(report.alerts, [])

    def test_caught_up_consumer_processes_nothing_new(self):
        log, _, _ = outage(SHORT_OUTAGE_HOURS)
        self.assertEqual(safe_resume(log, log.next_offset).processed, 0)


class FixLagAgeAlert(unittest.TestCase):
    def test_alert_fires_36_hours_into_the_outage(self):
        _, _, first_alert = outage(LONG_WEEKEND_HOURS)
        self.assertEqual(first_alert, RETENTION_HOURS // 2)

    def test_caught_up_consumer_has_no_lag_age(self):
        log = RetainedLog()
        log.append(0.0)
        self.assertEqual(lag_age_hours(log, log.next_offset, 10.0), 0.0)

    def test_young_lag_does_not_alert(self):
        log = RetainedLog()
        log.append(0.0)
        self.assertFalse(lag_alert_needed(log, 0, 35.0))

    def test_lag_half_way_to_retention_alerts(self):
        log = RetainedLog()
        log.append(0.0)
        self.assertTrue(lag_alert_needed(log, 0, 36.0))


if __name__ == "__main__":
    unittest.main()
