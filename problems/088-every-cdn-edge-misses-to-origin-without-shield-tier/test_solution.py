import unittest

from solution import (TTL_SECONDS, Cdn, naive_request, shielded_request, simulate,
                      zipf_cumulative_weights)

OBJECTS = 500
SECONDS = 600
REQUESTS_PER_SECOND = 500
SEED = 7


def run(handle_request, pop_count: int) -> Cdn:
    """Ten minutes of traffic for 500 thumbnails."""
    return simulate(handle_request, pop_count, OBJECTS, SECONDS, REQUESTS_PER_SECOND, SEED)


class ReproduceProblem(unittest.TestCase):
    def test_forty_pops_send_77420_requests_to_the_origin(self):
        self.assertEqual(run(naive_request, 40).origin.fetches, 77_420)

    def test_origin_load_grows_when_the_cdn_adds_pops(self):
        self.assertEqual(run(naive_request, 20).origin.fetches, 53_945)

    def test_one_hot_object_is_fetched_once_per_pop(self):
        cdn = Cdn(pop_count=40)
        for pop in range(40):
            naive_request(cdn, pop, "thumb-0", now=0)
        self.assertEqual(cdn.origin.fetches, 40)


class FixOriginShield(unittest.TestCase):
    def test_shield_cuts_origin_requests_to_4943(self):
        self.assertEqual(run(shielded_request, 40).origin.fetches, 4_943)

    def test_origin_load_no_longer_depends_on_pop_count(self):
        self.assertEqual(run(shielded_request, 20).origin.fetches,
                         run(shielded_request, 40).origin.fetches)

    def test_one_hot_object_is_fetched_once_for_all_pops(self):
        cdn = Cdn(pop_count=40)
        for pop in range(40):
            shielded_request(cdn, pop, "thumb-0", now=0)
        self.assertEqual(cdn.origin.fetches, 1)

    def test_origin_is_hit_at_most_once_per_object_per_ttl(self):
        cdn = run(shielded_request, 40)
        self.assertLessEqual(cdn.origin.fetches, OBJECTS * SECONDS // TTL_SECONDS)

    def test_edge_copy_expires_with_the_shield_copy(self):
        # Edge B first asks 50 s after the shield fetched: it may keep it 10 s, not 60.
        cdn = Cdn(pop_count=2)
        shielded_request(cdn, 0, "thumb-0", now=0)
        shielded_request(cdn, 1, "thumb-0", now=50)
        self.assertEqual(cdn.edge(1).fresh_until("thumb-0", 50), TTL_SECONDS)
        self.assertIsNone(cdn.edge(1).fresh_until("thumb-0", TTL_SECONDS))

    def test_expired_shield_copy_is_refetched(self):
        cdn = Cdn(pop_count=1)
        shielded_request(cdn, 0, "thumb-0", now=0)
        shielded_request(cdn, 0, "thumb-0", now=TTL_SECONDS)
        self.assertEqual(cdn.origin.fetches, 2)


class TrafficModel(unittest.TestCase):
    def test_zipf_weights_favour_low_ranks(self):
        cumulative = zipf_cumulative_weights(3)
        self.assertAlmostEqual(cumulative[-1], 1 + 1 / 2 + 1 / 3)

    def test_simulation_is_deterministic(self):
        first = simulate(naive_request, 5, 50, 30, 100, SEED)
        second = simulate(naive_request, 5, 50, 30, 100, SEED)
        self.assertEqual(first.origin.fetches, second.origin.fetches)


if __name__ == "__main__":
    unittest.main()
