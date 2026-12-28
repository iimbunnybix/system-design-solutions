import unittest

from solution import (
    CLIENT_TIMEOUT_MS,
    MAX_QUEUE_LENGTH,
    SERVICE_MS,
    arrival_times,
    bounded_serve,
    can_still_finish,
    naive_serve,
)

# 30 s at 150 req/s (capacity is 100 req/s), then 60 s back at a normal 50 req/s.
SPIKE = arrival_times([(150, 30), (50, 60)])
SPIKE_ONLY = arrival_times([(150, 30)])
CALM = arrival_times([(80, 30)])


class ReproduceProblem(unittest.TestCase):
    def test_most_work_during_the_spike_is_wasted(self):
        outcome = naive_serve(SPIKE_ONLY)
        self.assertEqual(outcome.on_time, 298)
        self.assertEqual(outcome.too_late, 4202)

    def test_whole_incident_answers_only_a_quarter_in_time(self):
        outcome = naive_serve(SPIKE)
        self.assertEqual((outcome.on_time, outcome.too_late), (1897, 5603))


class FixBoundedQueue(unittest.TestCase):
    def test_no_request_is_answered_after_its_client_gave_up(self):
        self.assertEqual(bounded_serve(SPIKE).too_late, 0)

    def test_server_answers_at_full_capacity_during_the_spike(self):
        outcome = bounded_serve(SPIKE_ONLY)
        capacity_per_second = 1_000 // SERVICE_MS
        self.assertGreaterEqual(outcome.on_time, 30 * capacity_per_second)

    def test_whole_incident_answers_three_times_more_in_time(self):
        outcome = bounded_serve(SPIKE)
        self.assertEqual((outcome.on_time, outcome.rejected), (6050, 1450))

    def test_every_request_is_accounted_for(self):
        outcome = bounded_serve(SPIKE)
        self.assertEqual(outcome.on_time + outcome.too_late + outcome.rejected, len(SPIKE))

    def test_normal_traffic_is_never_rejected(self):
        outcome = bounded_serve(CALM)
        self.assertEqual((outcome.on_time, outcome.rejected), (len(CALM), 0))


class FixDeadlineCheck(unittest.TestCase):
    def test_request_that_can_finish_in_time_is_started(self):
        self.assertTrue(can_still_finish(arrived_at=0, now=CLIENT_TIMEOUT_MS - SERVICE_MS))

    def test_request_that_would_finish_late_is_skipped(self):
        self.assertFalse(can_still_finish(arrived_at=0, now=CLIENT_TIMEOUT_MS - SERVICE_MS + 1))

    def test_queue_limit_leaves_headroom_inside_the_timeout(self):
        self.assertLessEqual(MAX_QUEUE_LENGTH * SERVICE_MS, CLIENT_TIMEOUT_MS // 2)


if __name__ == "__main__":
    unittest.main()
