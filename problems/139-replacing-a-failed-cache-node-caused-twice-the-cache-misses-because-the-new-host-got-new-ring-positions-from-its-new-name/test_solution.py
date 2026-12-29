import unittest

from solution import (Ring, keys_taken_from_healthy_nodes, moved_keys, naive_replace,
                      replace_keeping_tokens, ring_from_names, tokens_from_name)

NODE_NAMES = [f"cache-{number:02d}" for number in range(10)]
DEAD_NODE = "cache-03"
NEW_NODE = "cache-10"
KEYS = [f"product:{number}" for number in range(100_000)]


def original_ring() -> Ring:
    """The healthy ten-node cluster before the failure."""
    return ring_from_names(NODE_NAMES)


def keys_owned_by(ring: Ring, node: str) -> int:
    """How many test keys a node owns on a ring."""
    return sum(1 for key in KEYS if ring.owner(key) == node)


class ReproduceProblem(unittest.TestCase):
    def test_new_hostname_gets_different_tokens_than_the_dead_host(self):
        self.assertNotEqual(set(tokens_from_name(DEAD_NODE)), set(tokens_from_name(NEW_NODE)))

    def test_rebuilding_from_names_moves_almost_twice_the_dead_nodes_keys(self):
        before = original_ring()
        after = naive_replace(NODE_NAMES, DEAD_NODE, NEW_NODE)
        self.assertEqual(keys_owned_by(before, DEAD_NODE), 9_417)
        self.assertEqual(len(moved_keys(before, after, KEYS)), 18_491)

    def test_rebuilding_from_names_takes_keys_from_healthy_nodes(self):
        before = original_ring()
        after = naive_replace(NODE_NAMES, DEAD_NODE, NEW_NODE)
        self.assertEqual(keys_taken_from_healthy_nodes(before, after, KEYS, DEAD_NODE), 9_074)


class FixReplaceKeepingTokens(unittest.TestCase):
    def test_only_the_dead_nodes_keys_move(self):
        before = original_ring()
        after = replace_keeping_tokens(before, DEAD_NODE, NEW_NODE)
        self.assertEqual(len(moved_keys(before, after, KEYS)), 9_417)
        self.assertEqual(keys_taken_from_healthy_nodes(before, after, KEYS, DEAD_NODE), 0)

    def test_replacement_owns_exactly_the_dead_nodes_keys(self):
        before = original_ring()
        after = replace_keeping_tokens(before, DEAD_NODE, NEW_NODE)
        for key in KEYS[:5_000]:
            expected = NEW_NODE if before.owner(key) == DEAD_NODE else before.owner(key)
            self.assertEqual(after.owner(key), expected)

    def test_dead_node_is_gone_from_the_ring(self):
        after = replace_keeping_tokens(original_ring(), DEAD_NODE, NEW_NODE)
        self.assertNotIn(DEAD_NODE, after.nodes())
        self.assertIn(NEW_NODE, after.nodes())

    def test_original_ring_is_not_modified(self):
        before = original_ring()
        replace_keeping_tokens(before, DEAD_NODE, NEW_NODE)
        self.assertIn(DEAD_NODE, before.nodes())

    def test_replacing_a_node_that_is_not_on_the_ring_is_rejected(self):
        with self.assertRaises(ValueError):
            replace_keeping_tokens(original_ring(), "cache-99", NEW_NODE)

    def test_replacing_with_a_node_already_on_the_ring_is_rejected(self):
        with self.assertRaises(ValueError):
            replace_keeping_tokens(original_ring(), DEAD_NODE, "cache-04")


class RingBasics(unittest.TestCase):
    def test_key_after_the_last_token_wraps_to_the_first(self):
        # Real key positions are 64-bit numbers, far beyond token 20.
        ring = Ring({10: "a", 20: "b"})
        self.assertEqual(ring.owner("any-key"), "a")

    def test_empty_ring_is_rejected(self):
        with self.assertRaises(ValueError):
            Ring({})

    def test_same_key_always_maps_to_same_node(self):
        self.assertEqual(original_ring().owner("product:42"), original_ring().owner("product:42"))


if __name__ == "__main__":
    unittest.main()
