import unittest

from solution import (BIG_NODE_CAPACITY, CLUSTER, KEY_COUNT, SMALL_NODE_CAPACITY,
                      HashRing, cache_hit_rate, max_fill_ratio, measure_load,
                      min_fill_ratio, naive_vnode_counts, seeded_keys,
                      weighted_vnode_counts)

KEYS = seeded_keys(KEY_COUNT)


def loads_with(vnode_counts_for) -> list:
    """Place the seeded working set on the incident cluster."""
    return measure_load(CLUSTER, vnode_counts_for(CLUSTER), KEYS)


def small_nodes(loads: list) -> list:
    return [load for load in loads if load.capacity == SMALL_NODE_CAPACITY]


def big_nodes(loads: list) -> list:
    return [load for load in loads if load.capacity == BIG_NODE_CAPACITY]


class ReproduceProblem(unittest.TestCase):
    def setUp(self) -> None:
        self.loads = loads_with(naive_vnode_counts)

    def test_every_small_node_is_over_its_memory(self):
        for load in small_nodes(self.loads):
            self.assertGreater(load.fill_ratio, 1.4, load.node)

    def test_big_nodes_sit_mostly_empty(self):
        for load in big_nodes(self.loads):
            self.assertLess(load.fill_ratio, 0.4, load.node)

    def test_a_quarter_of_the_working_set_cannot_be_cached(self):
        evicted = sum(load.evicted for load in self.loads)
        self.assertEqual(evicted, 29_579)
        self.assertAlmostEqual(cache_hit_rate(self.loads), 0.7535, places=4)

    def test_small_and_big_nodes_get_about_the_same_keys(self):
        small_average = sum(l.keys for l in small_nodes(self.loads)) / 6
        big_average = sum(l.keys for l in big_nodes(self.loads)) / 2
        self.assertLess(abs(small_average - big_average) / big_average, 0.05)


class FixWeightedVnodes(unittest.TestCase):
    def setUp(self) -> None:
        self.loads = loads_with(weighted_vnode_counts)

    def test_big_node_gets_four_times_the_vnodes(self):
        counts = weighted_vnode_counts(CLUSTER)
        self.assertEqual(counts["old-1"], 160)
        self.assertEqual(counts["new-1"], 640)

    def test_no_node_is_over_its_memory(self):
        self.assertEqual(sum(load.evicted for load in self.loads), 0)
        self.assertEqual(cache_hit_rate(self.loads), 1.0)

    def test_fill_ratio_is_similar_on_every_node(self):
        self.assertLess(max_fill_ratio(self.loads), 0.95)
        self.assertGreater(min_fill_ratio(self.loads), 0.79)

    def test_every_key_is_still_assigned_exactly_once(self):
        self.assertEqual(sum(load.keys for load in self.loads), KEY_COUNT)


class EdgeCases(unittest.TestCase):
    def test_equal_capacity_cluster_gets_equal_vnodes_either_way(self):
        same_size = {"a": 8, "b": 8, "c": 8}
        self.assertEqual(weighted_vnode_counts(same_size, 160), naive_vnode_counts(same_size))

    def test_zero_capacity_node_is_rejected(self):
        with self.assertRaises(ValueError):
            weighted_vnode_counts({"a": 10, "broken": 0})

    def test_node_with_no_vnodes_is_rejected(self):
        with self.assertRaises(ValueError):
            HashRing({"a": 10, "b": 0})

    def test_tiny_node_still_gets_at_least_one_vnode(self):
        counts = weighted_vnode_counts({"tiny": 1, "huge": 1_000}, vnodes_for_smallest=1)
        self.assertEqual(counts, {"tiny": 1, "huge": 1_000})

    def test_same_key_always_maps_to_same_node(self):
        first = HashRing(weighted_vnode_counts(CLUSTER))
        second = HashRing(weighted_vnode_counts(CLUSTER))
        for key in KEYS[:500]:
            self.assertEqual(first.node_for(key), second.node_for(key))

    def test_single_node_ring_owns_every_key(self):
        ring = HashRing({"only": 3})
        for key in KEYS[:100]:
            self.assertEqual(ring.node_for(key), "only")


if __name__ == "__main__":
    unittest.main()
