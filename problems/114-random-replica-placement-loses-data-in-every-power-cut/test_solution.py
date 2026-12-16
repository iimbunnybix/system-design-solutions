import random
import unittest

from solution import (
    REPLICAS,
    build_copysets,
    chance_of_loss,
    copyset_placement,
    lost_chunks,
    naive_placement,
    partner_count,
)

SERVER_COUNT = 30
CHUNK_COUNT = 10_000
SHUFFLES = 2
SEED = 114


def random_cluster() -> list[frozenset[int]]:
    return naive_placement(SERVER_COUNT, CHUNK_COUNT, random.Random(SEED))


def copyset_cluster() -> list[frozenset[int]]:
    rng = random.Random(SEED)
    return copyset_placement(build_copysets(SERVER_COUNT, SHUFFLES, rng), CHUNK_COUNT, rng)


class ReproduceProblem(unittest.TestCase):
    def test_losing_any_three_servers_destroys_data_in_91_percent_of_cases(self):
        self.assertAlmostEqual(chance_of_loss(random_cluster(), SERVER_COUNT), 0.911, places=3)

    def test_losing_only_two_servers_is_always_safe(self):
        self.assertEqual(lost_chunks(random_cluster(), {0, 1}), 0)


class FixCopysets(unittest.TestCase):
    def test_loss_becomes_rare(self):
        self.assertAlmostEqual(chance_of_loss(copyset_cluster(), SERVER_COUNT), 0.005, places=3)

    def test_at_most_twenty_trios_hold_all_chunks(self):
        self.assertLessEqual(len(set(copyset_cluster())), 20)

    def test_every_chunk_still_has_three_different_servers(self):
        for holders in copyset_cluster():
            self.assertEqual(len(holders), REPLICAS)

    def test_losing_exactly_one_copyset_destroys_many_chunks_at_once(self):
        # The honest price of the fix: rare, but large.
        placement = copyset_cluster()
        self.assertGreater(lost_chunks(placement, set(placement[0])), 400)

    def test_each_server_has_three_or_four_partners_for_rebuilding(self):
        placement = copyset_cluster()
        for server in range(SERVER_COUNT):
            self.assertIn(partner_count(placement, server), (3, 4))


class FixBuildCopysets(unittest.TestCase):
    def test_every_server_is_used_even_if_the_count_is_not_a_multiple_of_three(self):
        for server_count in (3, 4, 5, 31, 32):
            with self.subTest(server_count=server_count):
                copysets = build_copysets(server_count, 1, random.Random(SEED))
                self.assertEqual(set().union(*copysets), set(range(server_count)))
                for copyset in copysets:
                    self.assertEqual(len(copyset), REPLICAS)

    def test_more_shuffles_give_more_partners_and_more_risk(self):
        rng = random.Random(SEED)
        few = copyset_placement(build_copysets(SERVER_COUNT, 1, rng), CHUNK_COUNT, rng)
        many = copyset_placement(build_copysets(SERVER_COUNT, 5, rng), CHUNK_COUNT, rng)
        self.assertGreater(partner_count(many, 0), partner_count(few, 0))
        self.assertGreater(chance_of_loss(many, SERVER_COUNT), chance_of_loss(few, SERVER_COUNT))

    def test_impossible_settings_are_rejected(self):
        with self.assertRaises(ValueError):
            build_copysets(2, 1, random.Random(SEED))
        with self.assertRaises(ValueError):
            build_copysets(30, 0, random.Random(SEED))


if __name__ == "__main__":
    unittest.main()
