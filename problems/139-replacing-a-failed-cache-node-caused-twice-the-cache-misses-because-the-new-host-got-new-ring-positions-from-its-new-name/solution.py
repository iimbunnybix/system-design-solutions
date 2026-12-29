"""Replace a failed node on a consistent-hash ring without reshuffling healthy nodes' keys.

A cache cluster places each node on the ring at positions ("tokens") derived from
its hostname. When a failed host was replaced by a new host with a new name, the
ring was rebuilt from the new list of names: the new host got brand-new tokens,
so it also took key ranges away from healthy nodes and the dead node's keys were
scattered. About twice the necessary share of keys moved and became cache misses.

The fix stores the token table as cluster metadata and gives the replacement the
dead node's exact tokens, so only the dead node's keys change owner.
"""
from __future__ import annotations

import bisect
import hashlib

VNODES_PER_NODE = 100      # tokens per node; more tokens = more even key spread
HASH_BYTES = 8             # use 64 bits of MD5 as a ring position


def ring_position(text: str) -> int:
    """A stable position on the ring for any string (keys and node tokens alike)."""
    digest = hashlib.md5(text.encode("utf-8")).digest()
    return int.from_bytes(digest[:HASH_BYTES], "big")


def tokens_from_name(node_name: str, vnodes: int = VNODES_PER_NODE) -> list[int]:
    """The original scheme: a node's tokens are computed from its hostname."""
    tokens = []
    for index in range(vnodes):
        tokens.append(ring_position(f"{node_name}#{index}"))
    return tokens


class Ring:
    """A consistent-hash ring: a sorted list of tokens, each owned by one node."""

    def __init__(self, token_owners: dict[int, str]) -> None:
        if not token_owners:
            raise ValueError("a ring needs at least one token")
        self.token_owners = dict(token_owners)
        self.sorted_tokens = sorted(self.token_owners)

    def owner(self, key: str) -> str:
        """The node owning a key: the first token clockwise from the key's position."""
        position = ring_position(key)
        index = bisect.bisect_right(self.sorted_tokens, position)
        # Past the last token we wrap around to the first one.
        if index == len(self.sorted_tokens):
            index = 0
        return self.token_owners[self.sorted_tokens[index]]

    def nodes(self) -> set[str]:
        """Every node that owns at least one token."""
        return set(self.token_owners.values())


def ring_from_names(node_names: list[str], vnodes: int = VNODES_PER_NODE) -> Ring:
    """Build a ring the original way: recompute every node's tokens from its name."""
    token_owners: dict[int, str] = {}
    for name in node_names:
        for token in tokens_from_name(name, vnodes):
            token_owners[token] = name
    return Ring(token_owners)


def naive_replace(node_names: list[str], dead_node: str, new_node: str) -> Ring:
    """The incident: swap the hostname in the list and rebuild the ring from names."""
    new_names = []
    for name in node_names:
        new_names.append(new_node if name == dead_node else name)
    return ring_from_names(new_names)


def replace_keeping_tokens(ring: Ring, dead_node: str, new_node: str) -> Ring:
    """The fix: hand the dead node's exact tokens to its replacement."""
    if dead_node not in ring.nodes():
        raise ValueError(f"{dead_node} is not on the ring")
    if new_node in ring.nodes():
        # Merging two nodes' ranges into one host would double its load silently.
        raise ValueError(f"{new_node} is already on the ring")
    token_owners = {}
    for token, owner in ring.token_owners.items():
        token_owners[token] = new_node if owner == dead_node else owner
    return Ring(token_owners)


def moved_keys(before: Ring, after: Ring, keys: list[str]) -> list[str]:
    """Keys whose owner differs between two rings (each one is a cache miss)."""
    moved = []
    for key in keys:
        if before.owner(key) != after.owner(key):
            moved.append(key)
    return moved


def keys_taken_from_healthy_nodes(before: Ring, after: Ring, keys: list[str],
                                  dead_node: str) -> int:
    """Moved keys that a healthy node had cached: misses the failure did not require."""
    needless = 0
    for key in moved_keys(before, after, keys):
        if before.owner(key) != dead_node:
            needless += 1
    return needless
