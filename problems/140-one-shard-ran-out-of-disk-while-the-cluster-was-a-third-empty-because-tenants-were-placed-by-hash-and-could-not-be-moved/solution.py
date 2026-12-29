"""Place tenants on shards by size through a directory, instead of by hash, so one can be moved.

A multi-tenant SaaS database assigned each tenant to a shard with
hash(tenant_id) % shard_count. Hashing spreads tenant *counts* evenly, not tenant
*sizes*, and a hash gives no way to move one tenant. When a few customers grew
large, their shards filled up while the cluster as a whole was half empty.

The fix keeps a tenant -> shard directory. New tenants go to the least-full shard,
and a rebalancer moves the smallest tenants off any shard above a high-water mark
to shards with room, so the big tenant stays put and little data is copied.
"""
from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass, field

SHARD_CAPACITY_GB = 1_000.0
HIGH_WATER_FRACTION = 0.85     # rebalance a shard above 85% full
FULL_FRACTION = 0.90           # above this a shard pages on-call (disk alert)
EXAMPLE_TENANT_COUNT = 300
EXAMPLE_SHARD_COUNT = 8
PARETO_SHAPE = 1.5             # many small tenants, a few large ones
SMALLEST_TENANT_GB = 5.0
LARGEST_SIGNUP_GB = 300.0
# Three customers that grew large after they signed up.
EXAMPLE_GROWTH_GB = {"tenant-017": 500.0, "tenant-120": 450.0, "tenant-233": 400.0}


def stable_hash(text: str) -> int:
    """A hash that is the same in every process (Python's hash() is salted per process)."""
    return int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:8], "big")


def naive_shard_for(tenant_id: str, shard_count: int) -> int:
    """The original placement: the shard is fixed by the tenant id forever."""
    return stable_hash(tenant_id) % shard_count


def naive_placement(tenant_sizes: dict[str, float], shard_count: int) -> list[float]:
    """GB used on each shard when tenants are placed by hash."""
    used = [0.0] * shard_count
    for tenant_id, size in tenant_sizes.items():
        used[naive_shard_for(tenant_id, shard_count)] += size
    return used


@dataclass
class Move:
    """One tenant copied from one shard to another by the rebalancer."""
    tenant_id: str
    from_shard: int
    to_shard: int
    size_gb: float


@dataclass
class TenantDirectory:
    """Where each tenant lives, plus how full each shard is."""
    shard_count: int
    capacity_gb: float = SHARD_CAPACITY_GB
    shard_of: dict[str, int] = field(default_factory=dict)
    size_of: dict[str, float] = field(default_factory=dict)

    def used_gb(self) -> list[float]:
        """GB used on each shard according to the directory."""
        used = [0.0] * self.shard_count
        for tenant_id, shard in self.shard_of.items():
            used[shard] += self.size_of[tenant_id]
        return used

    def add_tenant(self, tenant_id: str, size_gb: float) -> int:
        """Place a new tenant on the least-full shard and record it."""
        if tenant_id in self.shard_of:
            raise ValueError(f"{tenant_id} is already placed")
        if size_gb > self.capacity_gb * HIGH_WATER_FRACTION:
            # No shard can hold it with headroom; it needs a dedicated shard.
            raise ValueError(f"{tenant_id} ({size_gb:.0f} GB) is too big for a shared shard")
        used = self.used_gb()
        shard = used.index(min(used))
        self.shard_of[tenant_id] = shard
        self.size_of[tenant_id] = size_gb
        return shard

    def resize_tenant(self, tenant_id: str, size_gb: float) -> None:
        """Record that a tenant's data grew or shrank (it stays on its shard)."""
        self.size_of[tenant_id] = size_gb

    def tenants_on(self, shard: int) -> list[str]:
        """Tenants living on one shard, smallest first."""
        tenants = [tenant for tenant, home in self.shard_of.items() if home == shard]
        tenants.sort(key=self.size_of.__getitem__)
        return tenants


def best_target(used: list[float], size_gb: float, source: int, limit_gb: float) -> int | None:
    """The least-full shard (other than the source) that stays under the limit after the move."""
    best = None
    for shard, shard_used in enumerate(used):
        if shard == source or shard_used + size_gb > limit_gb:
            continue
        if best is None or shard_used < used[best]:
            best = shard
    return best


def rebalance(directory: TenantDirectory) -> list[Move]:
    """Move the smallest tenants off every shard above the high-water mark."""
    limit_gb = directory.capacity_gb * HIGH_WATER_FRACTION
    used = directory.used_gb()
    moves: list[Move] = []
    for source in range(directory.shard_count):
        # Smallest first: small tenants copy quickly, and the big tenant that
        # caused the growth usually stays where its data already is.
        for tenant_id in directory.tenants_on(source):
            if used[source] <= limit_gb:
                break
            size = directory.size_of[tenant_id]
            target = best_target(used, size, source, limit_gb)
            if target is None:
                continue
            directory.shard_of[tenant_id] = target
            used[source] -= size
            used[target] += size
            moves.append(Move(tenant_id, source, target, size))
    return moves


def full_shards(used: list[float], capacity_gb: float = SHARD_CAPACITY_GB) -> list[int]:
    """Shards above the paging threshold."""
    return [shard for shard, gb in enumerate(used) if gb > capacity_gb * FULL_FRACTION]


def place_all(tenant_sizes: dict[str, float], shard_count: int) -> TenantDirectory:
    """Sign tenants up one by one (in id order) through the directory."""
    directory = TenantDirectory(shard_count)
    for tenant_id in sorted(tenant_sizes):
        directory.add_tenant(tenant_id, tenant_sizes[tenant_id])
    return directory


def example_signup_sizes(seed: int = 7) -> dict[str, float]:
    """Seeded tenant sizes at signup: mostly small, a long tail of larger ones."""
    rng = random.Random(seed)
    sizes = {}
    for number in range(EXAMPLE_TENANT_COUNT):
        size = min(rng.paretovariate(PARETO_SHAPE) * SMALLEST_TENANT_GB, LARGEST_SIGNUP_GB)
        sizes[f"tenant-{number:03d}"] = round(size, 1)
    return sizes


def example_grown_sizes(seed: int = 7) -> dict[str, float]:
    """The same tenants after the three big customers grew."""
    sizes = example_signup_sizes(seed)
    sizes.update(EXAMPLE_GROWTH_GB)
    return sizes
