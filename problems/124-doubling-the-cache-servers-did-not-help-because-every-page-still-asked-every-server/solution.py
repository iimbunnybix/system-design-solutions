"""Doubling the cache servers did not make any of them less busy.

Each product page reads 100 cache keys in one batch. The keys are spread over
all servers, so a page sends a request to nearly every server, however many
there are. Handling a request costs a cache server much more than looking up
one more key in it, so new servers only made the batches smaller. This version
splits the servers into groups that each hold all the keys, and sends a page
to only one group.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass

# Cost model for one cache server, in microseconds of CPU.
COST_PER_REQUEST_US = 50
COST_PER_KEY_US = 1


def stable_hash(text: str) -> int:
    """The same number on every machine (Python's own hash() is not)."""
    return int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "big")


@dataclass
class ServerLoad:
    """Work done by one cache server."""

    requests: int = 0
    keys: int = 0

    @property
    def cpu_us(self) -> int:
        return self.requests * COST_PER_REQUEST_US + self.keys * COST_PER_KEY_US


class CacheCluster:
    """Servers split into groups; every group stores a full copy of the data."""

    def __init__(self, server_count: int, group_count: int = 1) -> None:
        if group_count < 1 or server_count < group_count or server_count % group_count != 0:
            raise ValueError("servers must divide evenly into the groups")
        self.group_count = group_count
        self.servers_per_group = server_count // group_count
        self.loads = [ServerLoad() for _ in range(server_count)]

    def servers_for_page(self, visitor_id: str, keys: list[str]) -> dict[int, list[str]]:
        """Decide which server is asked for which keys."""
        # One visitor always uses the same group, so repeat views see the same copy.
        group = stable_hash(f"visitor:{visitor_id}") % self.group_count
        first_server = group * self.servers_per_group
        keys_by_server: dict[int, list[str]] = {}
        for key in keys:
            server = first_server + stable_hash(f"key:{key}") % self.servers_per_group
            keys_by_server.setdefault(server, []).append(key)
        return keys_by_server

    def load_page(self, visitor_id: str, keys: list[str]) -> int:
        """Send one batch per server and return how many servers were asked."""
        keys_by_server = self.servers_for_page(visitor_id, keys)
        for server, server_keys in keys_by_server.items():
            self.loads[server].requests += 1
            self.loads[server].keys += len(server_keys)
        return len(keys_by_server)

    def busiest_server_cpu_us(self) -> int:
        """CPU time of the busiest server, which limits the whole cluster."""
        return max(load.cpu_us for load in self.loads)


def naive_scale_out(old_server_count: int) -> CacheCluster:
    """Original: double the servers and spread the keys over all of them."""
    return CacheCluster(old_server_count * 2, group_count=1)


def scale_out_with_copy(old_server_count: int) -> CacheCluster:
    """Fixed: the new servers form a second group with its own copy of the data."""
    return CacheCluster(old_server_count * 2, group_count=2)
