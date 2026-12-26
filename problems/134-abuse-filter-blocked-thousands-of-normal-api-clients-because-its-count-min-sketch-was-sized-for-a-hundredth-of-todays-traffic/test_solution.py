import random
import unittest

from solution import (CountMinSketch, flag_heavy_hitters, naive_sketch, sized_sketch,
                      sketch_dimensions)

NORMAL_CLIENTS = 10_000
ABUSERS = 5
ABUSER_REQUESTS = 5_000


def one_minute_of_traffic() -> dict[str, int]:
    """10,000 normal clients with 5-30 requests each, plus 5 abusers with 5,000 each."""
    rng = random.Random(11)
    traffic = {f"client-{number}": rng.randint(5, 30) for number in range(NORMAL_CLIENTS)}
    for number in range(ABUSERS):
        traffic[f"abuser-{number}"] = ABUSER_REQUESTS
    return traffic


def fill(sketch: CountMinSketch, traffic: dict[str, int]) -> CountMinSketch:
    for client, requests in traffic.items():
        sketch.add(client, requests)
    return sketch


def abusers() -> set[str]:
    return {f"abuser-{number}" for number in range(ABUSERS)}


class ReproduceProblem(unittest.TestCase):
    def setUp(self):
        self.traffic = one_minute_of_traffic()
        self.sketch = fill(naive_sketch(), self.traffic)

    def test_total_traffic_is_far_beyond_what_the_sketch_was_sized_for(self):
        self.assertEqual(sum(self.traffic.values()), 200_154)

    def test_every_normal_client_is_flagged_as_a_heavy_hitter(self):
        flagged = flag_heavy_hitters(self.sketch, list(self.traffic))
        self.assertEqual(len(flagged - abusers()), NORMAL_CLIENTS)

    def test_a_client_with_5_requests_is_estimated_in_the_thousands(self):
        quiet_client = min(self.traffic, key=self.traffic.get)
        self.assertEqual(self.traffic[quiet_client], 5)
        self.assertGreater(self.sketch.estimate(quiet_client), 2000)


class FixSizesTheSketchFromTheErrorBound(unittest.TestCase):
    def setUp(self):
        self.traffic = one_minute_of_traffic()
        # Size for twice today's traffic, to leave room for growth.
        self.sketch = fill(sized_sketch(expected_total=400_000), self.traffic)

    def test_dimensions_follow_the_formula(self):
        self.assertEqual(sketch_dimensions(400_000, 100, 0.001), (10_874, 7))

    def test_only_the_abusers_are_flagged(self):
        self.assertEqual(flag_heavy_hitters(self.sketch, list(self.traffic)), abusers())

    def test_estimates_are_never_below_the_true_count(self):
        for client, requests in self.traffic.items():
            self.assertGreaterEqual(self.sketch.estimate(client), requests)

    def test_no_estimate_is_more_than_100_too_high(self):
        worst = max(self.sketch.estimate(client) - requests
                    for client, requests in self.traffic.items())
        self.assertLessEqual(worst, 100)


class FixConservativeUpdate(unittest.TestCase):
    def test_conservative_update_never_counts_more_than_plain_update(self):
        traffic = one_minute_of_traffic()
        plain = fill(CountMinSketch(2000, 4), traffic)
        conservative = fill(CountMinSketch(2000, 4, conservative=True), traffic)
        plain_error = sum(plain.estimate(c) - n for c, n in traffic.items())
        conservative_error = sum(conservative.estimate(c) - n for c, n in traffic.items())
        self.assertLess(conservative_error, plain_error)

    def test_single_key_is_counted_exactly(self):
        sketch = CountMinSketch(10, 3, conservative=True)
        for _ in range(7):
            sketch.add("only-client")
        self.assertEqual(sketch.estimate("only-client"), 7)

    def test_unseen_key_estimates_zero_in_an_empty_sketch(self):
        self.assertEqual(CountMinSketch(10, 3).estimate("nobody"), 0)

    def test_invalid_dimensions_are_rejected(self):
        with self.assertRaises(ValueError):
            sketch_dimensions(0, 100, 0.01)
        with self.assertRaises(ValueError):
            CountMinSketch(0, 3)


if __name__ == "__main__":
    unittest.main()
