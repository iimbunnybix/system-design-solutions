import unittest

from solution import Machine, best_possible_minutes, naive_run_job, run_job, split_into_pieces

ITEM_COUNT = 240_000
NORMAL_SPEED = 100
SLOW_SPEED = 25
PIECE_SIZE = 500
# Asking for a piece takes six seconds.
MINUTES_PER_FETCH = 0.1


def healthy_machines(count: int) -> list[Machine]:
    return [Machine(f"machine-{number}", NORMAL_SPEED) for number in range(count)]


def one_slow_machine() -> list[Machine]:
    """19 healthy machines and one that works at a quarter of the speed."""
    return healthy_machines(19) + [Machine("slow", SLOW_SPEED)]


class ReproduceProblem(unittest.TestCase):
    def test_job_takes_two_hours_when_all_machines_are_healthy(self):
        self.assertEqual(naive_run_job(ITEM_COUNT, healthy_machines(20)).finished_after_minutes, 120)

    def test_one_slow_machine_makes_the_job_four_times_longer(self):
        result = naive_run_job(ITEM_COUNT, one_slow_machine())
        self.assertEqual(result.finished_after_minutes, 480)

    def test_slow_machine_gets_as_much_work_as_the_others(self):
        result = naive_run_job(ITEM_COUNT, one_slow_machine())
        self.assertEqual(set(result.items_done.values()), {12_000})


class FixSmallPieces(unittest.TestCase):
    def setUp(self):
        self.result = run_job(ITEM_COUNT, one_slow_machine(), PIECE_SIZE, MINUTES_PER_FETCH)

    def test_job_finishes_close_to_the_best_possible_time(self):
        self.assertAlmostEqual(self.result.finished_after_minutes, 140.7, places=1)
        self.assertAlmostEqual(best_possible_minutes(ITEM_COUNT, one_slow_machine()), 124.7, places=1)

    def test_slow_machine_does_less_work(self):
        self.assertEqual(self.result.items_done["slow"], 3_500)

    def test_every_item_is_processed_exactly_once(self):
        self.assertEqual(sum(self.result.items_done.values()), ITEM_COUNT)


class FixPieceSize(unittest.TestCase):
    def minutes_with(self, piece_size: int) -> float:
        result = run_job(ITEM_COUNT, one_slow_machine(), piece_size, MINUTES_PER_FETCH)
        return result.finished_after_minutes

    def test_pieces_as_large_as_the_old_share_do_not_help(self):
        self.assertAlmostEqual(self.minutes_with(12_000), 480.1, places=1)

    def test_tiny_pieces_waste_the_time_on_asking_for_work(self):
        self.assertAlmostEqual(self.minutes_with(10), 247.6, places=1)

    def test_last_piece_may_be_smaller(self):
        self.assertEqual(split_into_pieces(1_100, 500), [500, 500, 100])


class FixEdgeCases(unittest.TestCase):
    def test_uneven_division_loses_no_items_in_the_old_plan(self):
        result = naive_run_job(10, healthy_machines(3))
        self.assertEqual(sorted(result.items_done.values()), [3, 3, 4])

    def test_empty_job_is_finished_at_once(self):
        self.assertEqual(run_job(0, healthy_machines(2), PIECE_SIZE).finished_after_minutes, 0)

    def test_more_machines_than_pieces_is_fine(self):
        result = run_job(500, healthy_machines(3), PIECE_SIZE)
        self.assertEqual(sorted(result.items_done.values()), [0, 0, 500])

    def test_invalid_input_is_refused(self):
        with self.assertRaises(ValueError):
            run_job(10, [], PIECE_SIZE)
        with self.assertRaises(ValueError):
            run_job(10, [Machine("broken", 0)], PIECE_SIZE)
        with self.assertRaises(ValueError):
            run_job(10, healthy_machines(1), piece_size=0)


if __name__ == "__main__":
    unittest.main()
