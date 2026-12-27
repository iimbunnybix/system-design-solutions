import random
import unittest
import uuid

from solution import (CACHED_PAGES, KEYS_PER_LEAF_PAGE, BTreeLeafLevel, Uuid7Generator,
                      insert_all, naive_order_ids, time_ordered_order_ids)

START_MS = 1_767_225_600_000  # 2026-01-01T00:00:00Z
ORDERS = 20_000


class ReproduceProblem(unittest.TestCase):
    def test_small_table_fits_in_cache_and_inserts_are_cheap(self):
        report = insert_all(naive_order_ids(2_000, seed=1))
        self.assertEqual(report.recent_disk_reads_per_1000_inserts, 0.0)

    def test_insert_cost_grows_as_the_table_outgrows_the_cache(self):
        medium = insert_all(naive_order_ids(5_000, seed=1))
        large = insert_all(naive_order_ids(ORDERS, seed=1))
        self.assertGreater(large.recent_disk_reads_per_1000_inserts,
                           3 * medium.recent_disk_reads_per_1000_inserts)
        self.assertGreater(large.recent_disk_reads_per_1000_inserts, 750)

    def test_random_keys_leave_pages_about_two_thirds_full(self):
        report = insert_all(naive_order_ids(ORDERS, seed=1))
        self.assertLess(report.average_fill, 0.75)


class FixTimeOrderedIds(unittest.TestCase):
    def test_inserts_need_no_disk_reads_at_any_size(self):
        report = insert_all(time_ordered_order_ids(ORDERS, seed=1, start_ms=START_MS))
        self.assertEqual(report.recent_disk_reads_per_1000_inserts, 0.0)

    def test_pages_are_full_so_the_index_is_smaller(self):
        random_keys = insert_all(naive_order_ids(ORDERS, seed=1))
        ordered_keys = insert_all(time_ordered_order_ids(ORDERS, seed=1, start_ms=START_MS))
        self.assertEqual(ordered_keys.average_fill, 1.0)
        self.assertEqual(ordered_keys.leaf_pages, ORDERS // KEYS_PER_LEAF_PAGE)
        self.assertLess(ordered_keys.leaf_pages, random_keys.leaf_pages)

    def test_ids_increase_even_within_one_millisecond(self):
        ids = time_ordered_order_ids(1_000, seed=2, start_ms=START_MS, orders_per_ms=10)
        self.assertEqual(ids, sorted(ids))
        self.assertEqual(len(set(ids)), 1_000)

    def test_ids_are_valid_version_7_uuids(self):
        new_id = Uuid7Generator(random.Random(3)).next_id(START_MS)
        self.assertEqual(new_id.version, 7)
        self.assertEqual(new_id.variant, uuid.RFC_4122)
        self.assertEqual(new_id.int >> 80, START_MS)

    def test_two_nodes_generate_different_ids_in_the_same_millisecond(self):
        node_a = Uuid7Generator(random.Random(10)).next_id(START_MS)
        node_b = Uuid7Generator(random.Random(11)).next_id(START_MS)
        self.assertNotEqual(node_a, node_b)


class LeafLevelModel(unittest.TestCase):
    def test_every_key_is_stored_once_and_in_order(self):
        index = BTreeLeafLevel()
        keys = [key.int for key in naive_order_ids(3_000, seed=4)]
        for key in keys:
            index.insert(key)
        stored = [key for page in index.pages for key in page.keys]
        self.assertEqual(stored, sorted(keys))

    def test_cache_never_holds_more_than_its_size(self):
        index = BTreeLeafLevel()
        for key in naive_order_ids(10_000, seed=5):
            index.insert(key.int)
        self.assertLessEqual(len(index.cache), CACHED_PAGES)


if __name__ == "__main__":
    unittest.main()
