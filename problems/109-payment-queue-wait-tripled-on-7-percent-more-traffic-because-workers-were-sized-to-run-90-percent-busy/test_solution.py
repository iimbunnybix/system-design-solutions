import math
import unittest

from solution import (ACTUAL_PEAK_PER_SECOND, FORECAST_PEAK_PER_SECOND, MEAN_SERVICE_SECONDS,
                      WAIT_P99_TARGET_SECONDS, naive_workers_for_utilisation, offered_load,
                      percentile_of, probability_of_waiting, simulate_waits,
                      wait_percentile_seconds, workers_for_wait_target)

SIMULATED_REQUESTS = 200_000
WARM_UP_REQUESTS = 20_000   # skip the start, when the queue is still empty
SEED = 1


def model_p99_ms(workers: int, arrival_rate: float) -> float:
    return wait_percentile_seconds(workers, arrival_rate, MEAN_SERVICE_SECONDS) * 1000


def simulated_p99_ms(workers: int, arrival_rate: float) -> float:
    waits = simulate_waits(workers, arrival_rate, MEAN_SERVICE_SECONDS, SIMULATED_REQUESTS, SEED)
    return percentile_of(waits[WARM_UP_REQUESTS:]) * 1000


def planned_workers() -> int:
    return naive_workers_for_utilisation(FORECAST_PEAK_PER_SECOND, MEAN_SERVICE_SECONDS)


class ReproduceProblem(unittest.TestCase):
    def test_utilisation_plan_gives_45_workers(self):
        self.assertEqual(planned_workers(), 45)

    def test_plan_already_misses_the_wait_target_at_the_forecast_peak(self):
        self.assertAlmostEqual(model_p99_ms(planned_workers(), FORECAST_PEAK_PER_SECOND), 14.1, places=1)

    def test_seven_percent_more_traffic_triples_the_p99_wait(self):
        at_forecast = model_p99_ms(planned_workers(), FORECAST_PEAK_PER_SECOND)
        on_sale_day = model_p99_ms(planned_workers(), ACTUAL_PEAK_PER_SECOND)
        self.assertAlmostEqual(on_sale_day, 42.2, places=1)
        self.assertGreater(on_sale_day / at_forecast, 2.9)

    def test_simulated_queue_shows_the_same_blow_up(self):
        at_forecast = simulated_p99_ms(planned_workers(), FORECAST_PEAK_PER_SECOND)
        on_sale_day = simulated_p99_ms(planned_workers(), ACTUAL_PEAK_PER_SECOND)
        self.assertGreater(on_sale_day, 2 * at_forecast)


class FixSizeFromQueueingModel(unittest.TestCase):
    def test_sale_day_traffic_needs_50_workers(self):
        self.assertEqual(workers_for_wait_target(ACTUAL_PEAK_PER_SECOND, MEAN_SERVICE_SECONDS), 50)

    def test_chosen_pool_meets_the_wait_target_in_the_model(self):
        workers = workers_for_wait_target(ACTUAL_PEAK_PER_SECOND, MEAN_SERVICE_SECONDS)
        self.assertLessEqual(model_p99_ms(workers, ACTUAL_PEAK_PER_SECOND),
                             WAIT_P99_TARGET_SECONDS * 1000)

    def test_one_worker_fewer_would_miss_the_target(self):
        workers = workers_for_wait_target(ACTUAL_PEAK_PER_SECOND, MEAN_SERVICE_SECONDS)
        self.assertGreater(model_p99_ms(workers - 1, ACTUAL_PEAK_PER_SECOND),
                           WAIT_P99_TARGET_SECONDS * 1000)

    def test_simulated_queue_stays_near_the_target(self):
        workers = workers_for_wait_target(ACTUAL_PEAK_PER_SECOND, MEAN_SERVICE_SECONDS)
        self.assertLess(simulated_p99_ms(workers, ACTUAL_PEAK_PER_SECOND), 12.0)

    def test_fixed_pool_runs_at_86_percent_busy_not_90(self):
        workers = workers_for_wait_target(ACTUAL_PEAK_PER_SECOND, MEAN_SERVICE_SECONDS)
        busy = offered_load(ACTUAL_PEAK_PER_SECOND, MEAN_SERVICE_SECONDS) / workers
        self.assertAlmostEqual(busy, 0.86)


class ErlangCFormula(unittest.TestCase):
    def test_two_workers_at_one_erlang_wait_one_third_of_the_time(self):
        self.assertAlmostEqual(probability_of_waiting(2, 1.0), 1 / 3)

    def test_single_worker_waits_with_probability_equal_to_utilisation(self):
        self.assertAlmostEqual(probability_of_waiting(1, 0.7), 0.7)

    def test_overloaded_pool_always_waits(self):
        self.assertEqual(probability_of_waiting(10, 10.0), 1.0)
        self.assertEqual(wait_percentile_seconds(10, 600, 0.02), math.inf)

    def test_lightly_loaded_pool_has_zero_p99_wait(self):
        self.assertEqual(wait_percentile_seconds(20, 100, 0.02), 0.0)

    def test_no_traffic_still_needs_one_worker(self):
        self.assertEqual(workers_for_wait_target(0, MEAN_SERVICE_SECONDS), 1)


if __name__ == "__main__":
    unittest.main()
