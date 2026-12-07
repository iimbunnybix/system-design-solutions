"""Give each cache node a share of the hash ring proportional to its memory.

A cache cluster mixed old small nodes with new nodes that have 4x the memory,
but every node got the same number of virtual nodes (vnodes) on the
consistent-hash ring. Equal vnodes mean an equal share of keys, so the small
nodes ran out of memory and evicted keys while the big nodes sat mostly empty.

The fix gives each node a vnode count proportional to its capacity (its
weight), so every node holds about the same fraction of its own memory.
"""
from __future__ import annotations

import bisect
import hashlib
import random
from dataclasses import dataclass

VNODES_PER_NODE = 160          # what the original setup gave every node
VNODES_PER_SMALLEST_NODE = 160  # fixed setup: the smallest node gets this many
HASH_BYTES = 8                 # 64-bit ring positions
KEY_SEED = 42

# The incident cluster: capacity is how many cache entries fit in memory.
SMALL_NODE_CAPACITY = 10_000
BIG_NODE_CAPACITY = 4 * SMALL_NODE_CAPACITY
CLUSTER = {
    "old-1": SMALL_NODE_CAPACITY, "old-2": SMALL_NODE_CAPACITY,
    "old-3": SMALL_NODE_CAPACITY, "old-4": SMALL_NODE_CAPACITY,
    "old-5": SMALL_NODE_CAPACITY, "old-6": SMALL_NODE_CAPACITY,
    "new-1": BIG_NODE_CAPACITY, "new-2": BIG_NODE_CAPACITY,
}
KEY_COUNT = 120_000            # working set: 86% of the cluster's total memory


def ring_position(text: str) -> int:
    """Map a string to a point on the ring (md5 for spread, not security)."""
    digest = hashlib.md5(text.encode()).digest()
    return int.from_bytes(digest[:HASH_BYTES], "big")


class HashRing:
    """A consistent-hash ring where each node owns a given number of vnodes."""

    def __init__(self, vnode_counts: dict[str, int]) -> None:
        self.positions: list[int] = []
        self.owner_at: dict[int, str] = {}
        for node, count in sorted(vnode_counts.items()):
            if count < 1:
                raise ValueError(f"{node} needs at least one vnode, got {count}")
            for index in range(count):
                self._place(node, f"{node}#vnode-{index}")
        self.positions.sort()

    def _place(self, node: str, vnode_name: str) -> None:
        """Put one vnode on the ring; skip forward on a (very rare) collision."""
        position = ring_position(vnode_name)
        while position in self.owner_at:
            position += 1
        self.owner_at[position] = node
        self.positions.append(position)

    def node_for(self, key: str) -> str:
        """The owner is the first vnode clockwise from the key's position."""
        index = bisect.bisect_right(self.positions, ring_position(key))
        # Past the last vnode the ring wraps around to the first one.
        if index == len(self.positions):
            index = 0
        return self.owner_at[self.positions[index]]


def naive_vnode_counts(capacities: dict[str, int]) -> dict[str, int]:
    """Original setup: every node gets the same vnodes, whatever its memory."""
    counts = {}
    for node in capacities:
        counts[node] = VNODES_PER_NODE
    return counts


def weighted_vnode_counts(capacities: dict[str, int],
                          vnodes_for_smallest: int = VNODES_PER_SMALLEST_NODE) -> dict[str, int]:
    """Fixed setup: vnodes proportional to capacity, smallest node as the unit."""
    smallest = min(capacities.values())
    if smallest <= 0:
        raise ValueError("every node needs a positive capacity")
    counts = {}
    for node, capacity in capacities.items():
        # A node with 4x the memory gets 4x the ring, so 4x the keys.
        counts[node] = round(vnodes_for_smallest * capacity / smallest)
    return counts


def seeded_keys(count: int, seed: int = KEY_SEED) -> list[str]:
    """Realistic-looking cache keys, reproducible from the seed."""
    rng = random.Random(seed)
    keys = []
    for _ in range(count):
        keys.append(f"user:{rng.getrandbits(48):012x}:profile")
    return keys


def keys_per_node(ring: HashRing, keys: list[str]) -> dict[str, int]:
    """How many of the keys each node is responsible for."""
    counts: dict[str, int] = {}
    for key in keys:
        node = ring.node_for(key)
        counts[node] = counts.get(node, 0) + 1
    return counts


@dataclass
class NodeLoad:
    node: str
    keys: int
    capacity: int

    @property
    def fill_ratio(self) -> float:
        """Keys assigned divided by keys that fit; above 1.0 means evictions."""
        return self.keys / self.capacity

    @property
    def evicted(self) -> int:
        """Keys this node cannot hold, so every read of them is a miss."""
        return max(0, self.keys - self.capacity)


def measure_load(capacities: dict[str, int], vnode_counts: dict[str, int],
                 keys: list[str]) -> list[NodeLoad]:
    """Build the ring, place the keys and report each node's load vs memory."""
    counts = keys_per_node(HashRing(vnode_counts), keys)
    loads = []
    for node in sorted(capacities):
        loads.append(NodeLoad(node, counts.get(node, 0), capacities[node]))
    return loads


def cache_hit_rate(loads: list[NodeLoad]) -> float:
    """Share of the working set that fits in memory (a cap on the hit rate)."""
    total_keys = 0
    cached_keys = 0
    for load in loads:
        total_keys += load.keys
        cached_keys += load.keys - load.evicted
    return cached_keys / total_keys


def max_fill_ratio(loads: list[NodeLoad]) -> float:
    """The fullest node, relative to its own memory."""
    return max(load.fill_ratio for load in loads)


def min_fill_ratio(loads: list[NodeLoad]) -> float:
    """The emptiest node, relative to its own memory."""
    return min(load.fill_ratio for load in loads)
