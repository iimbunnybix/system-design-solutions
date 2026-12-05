"""Stop one big tenant from evicting every other tenant's hot keys in a shared cache.

A multi-tenant SaaS keeps one LRU cache for all tenants. When the largest
customer runs a catalogue sync, it reads tens of thousands of distinct keys.
In a shared LRU every one of those reads pushes out the least recently used
entry, whoever owns it, so the small tenants' hot keys are evicted before they
are read again and their hit rate collapses.

The fix gives each tenant a guaranteed share of the capacity. A tenant may
borrow space nobody else is using, but when the cache is full the entry to
evict comes from the tenant that is furthest over its share. A tenant using
no more than its share is never evicted to make room for someone else.
"""
from __future__ import annotations

import random
from collections import OrderedDict
from dataclasses import dataclass
from typing import Protocol

CACHE_CAPACITY = 10_000
SMALL_TENANTS = 9
SMALL_TENANT_HOT_KEYS = 800       # each small tenant's working set
BIG_TENANT_SYNC_KEYS = 50_000     # distinct keys the big tenant's sync reads
BIG_TENANT_REQUEST_SHARE = 0.5    # half of all reads come from the sync
WARMUP_REQUESTS = 50_000
MEASURED_REQUESTS = 100_000
BIG_TENANT = "big-tenant"


class TenantCache(Protocol):
    """What the read path needs from a cache shared by tenants."""

    def get(self, tenant: str, key: str) -> object | None: ...
    def put(self, tenant: str, key: str, value: object) -> None: ...


class SharedLRUCache:
    """Original cache: one LRU list for every tenant's entries."""

    def __init__(self, capacity: int) -> None:
        if capacity < 1:
            raise ValueError("capacity must be at least 1")
        self.capacity = capacity
        self.entries: OrderedDict[tuple[str, str], object] = OrderedDict()

    def get(self, tenant: str, key: str) -> object | None:
        """Return the value (marking it newest) or None on a miss."""
        entry_key = (tenant, key)
        if entry_key not in self.entries:
            return None
        self.entries.move_to_end(entry_key)
        return self.entries[entry_key]

    def put(self, tenant: str, key: str, value: object) -> None:
        """Insert a value, evicting the oldest entry of ANY tenant if full."""
        self.entries[(tenant, key)] = value
        self.entries.move_to_end((tenant, key))
        if len(self.entries) > self.capacity:
            self.entries.popitem(last=False)


class QuotaLRUCache:
    """Fix: one LRU per tenant, with guaranteed shares and borrowing."""

    def __init__(self, capacity: int, tenants: list[str]) -> None:
        if capacity < len(tenants) or not tenants:
            raise ValueError("need at least one tenant and one slot per tenant")
        self.capacity = capacity
        # Equal shares; any remainder is free space that anyone may borrow.
        self.share = capacity // len(tenants)
        self.entries: dict[str, OrderedDict[str, object]] = {
            tenant: OrderedDict() for tenant in tenants}

    def usage(self, tenant: str) -> int:
        """Entries a tenant currently holds."""
        return len(self._entries_of(tenant))

    def get(self, tenant: str, key: str) -> object | None:
        """Return the value (marking it newest for its tenant) or None."""
        tenant_entries = self._entries_of(tenant)
        if key not in tenant_entries:
            return None
        tenant_entries.move_to_end(key)
        return tenant_entries[key]

    def put(self, tenant: str, key: str, value: object) -> None:
        """Insert a value; if full, evict from the tenant most over its share."""
        tenant_entries = self._entries_of(tenant)
        tenant_entries[key] = value
        tenant_entries.move_to_end(key)
        if self._total_entries() > self.capacity:
            victim = self._most_over_share()
            self.entries[victim].popitem(last=False)

    def _most_over_share(self) -> str:
        """The tenant whose usage exceeds its share by the most.

        Shares add up to at most the capacity, so when the cache is over
        capacity at least one tenant is over its share; a tenant within its
        share is never chosen.
        """
        victim = ""
        largest_excess = 0
        for tenant, tenant_entries in self.entries.items():
            excess = len(tenant_entries) - self.share
            if excess > largest_excess:
                victim = tenant
                largest_excess = excess
        return victim

    def _total_entries(self) -> int:
        """Entries across all tenants."""
        return sum(len(tenant_entries) for tenant_entries in self.entries.values())

    def _entries_of(self, tenant: str) -> OrderedDict[str, object]:
        """A tenant's LRU list; unknown tenants are a configuration error."""
        if tenant not in self.entries:
            raise KeyError(f"unknown tenant {tenant!r}")
        return self.entries[tenant]


def small_tenant_names() -> list[str]:
    """tenant-1 .. tenant-9."""
    return [f"tenant-{number}" for number in range(1, SMALL_TENANTS + 1)]


def all_tenant_names() -> list[str]:
    """Every tenant that shares the cache."""
    return small_tenant_names() + [BIG_TENANT]


@dataclass
class HitCounter:
    """Hits and reads for the small tenants only."""
    hits: int = 0
    reads: int = 0

    def hit_rate(self) -> float:
        """Share of small-tenant reads served from the cache."""
        return self.hits / self.reads if self.reads else 0.0


class Workload:
    """Seeded mix of small-tenant hot-key reads and the big tenant's sync."""

    def __init__(self, seed: int, sync_running: bool) -> None:
        self.rng = random.Random(seed)
        self.sync_running = sync_running
        self.next_sync_key = 0
        self.small_tenants = small_tenant_names()

    def next_read(self) -> tuple[str, str]:
        """The (tenant, key) of the next read."""
        if self.sync_running and self.rng.random() < BIG_TENANT_REQUEST_SHARE:
            # The sync walks its catalogue in order, wrapping around.
            key = f"sku-{self.next_sync_key}"
            self.next_sync_key = (self.next_sync_key + 1) % BIG_TENANT_SYNC_KEYS
            return BIG_TENANT, key
        tenant = self.rng.choice(self.small_tenants)
        return tenant, f"item-{self.rng.randrange(SMALL_TENANT_HOT_KEYS)}"


def read_through(cache: TenantCache, tenant: str, key: str) -> bool:
    """Serve one read; on a miss load from the database and cache it."""
    if cache.get(tenant, key) is not None:
        return True
    cache.put(tenant, key, f"row:{tenant}:{key}")
    return False


def small_tenant_hit_rate(cache: TenantCache, sync_running: bool, seed: int = 7) -> float:
    """Warm the cache, then measure the small tenants' hit rate."""
    workload = Workload(seed, sync_running)
    counter = HitCounter()
    for request_number in range(WARMUP_REQUESTS + MEASURED_REQUESTS):
        tenant, key = workload.next_read()
        hit = read_through(cache, tenant, key)
        if request_number >= WARMUP_REQUESTS and tenant != BIG_TENANT:
            counter.reads += 1
            counter.hits += int(hit)
    return counter.hit_rate()
