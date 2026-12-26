"""Age LFU frequency counts so last season's hits cannot squat in the cache.

The product-page cache evicted the least frequently used entry. Counts only
ever grew, so the products that were hot last season held counts in the
hundreds long after anyone stopped viewing them. When the new collection
launched, each new product entered with a count of 1, was the least frequent
entry in the cache, and was evicted by the next new product: the new hot set
could never stay cached. This module halves every count at a fixed interval
of accesses (the "aging" used by TinyLFU-style caches), so frequency reflects
recent popularity and stale entries decay out.
"""
from __future__ import annotations

from typing import Hashable

# Halve all counts after this many accesses per cache slot. Larger values
# remember popularity longer; smaller values react faster to change.
AGING_ACCESSES_PER_SLOT = 10


class NaiveLfuCache:
    """Original cache: evict the entry with the smallest lifetime access count."""

    def __init__(self, capacity: int) -> None:
        if capacity < 1:
            raise ValueError("capacity must be at least 1")
        self.capacity = capacity
        self.counts: dict[Hashable, int] = {}
        self.hits = 0
        self.misses = 0

    def access(self, key: Hashable) -> bool:
        """Record one request for ``key``; return True on a cache hit."""
        if key in self.counts:
            self.counts[key] += 1
            self.hits += 1
            self.after_access()
            return True
        self.misses += 1
        if len(self.counts) >= self.capacity:
            self.evict_least_frequent()
        self.counts[key] = 1
        self.after_access()
        return False

    def evict_least_frequent(self) -> None:
        """Remove the entry with the lowest count; ties go to the oldest entry.

        dicts keep insertion order, and min() returns the first minimum, so
        the earliest-inserted entry among equal counts is evicted.
        """
        victim = min(self.counts, key=self.counts.__getitem__)
        del self.counts[victim]

    def after_access(self) -> None:
        """Hook for subclasses; the naive cache never forgets anything."""

    def hit_rate(self) -> float:
        total = self.hits + self.misses
        return self.hits / total if total else 0.0

    def reset_stats(self) -> None:
        self.hits = 0
        self.misses = 0


class AgingLfuCache(NaiveLfuCache):
    """Fixed cache: every ``capacity * AGING_ACCESSES_PER_SLOT`` accesses, halve all counts."""

    def __init__(self, capacity: int,
                 accesses_per_slot: int = AGING_ACCESSES_PER_SLOT) -> None:
        super().__init__(capacity)
        self.aging_period = capacity * accesses_per_slot
        self.accesses_since_aging = 0

    def after_access(self) -> None:
        """Count accesses and age all entries when a period completes."""
        self.accesses_since_aging += 1
        if self.accesses_since_aging >= self.aging_period:
            self.age_counts()
            self.accesses_since_aging = 0

    def age_counts(self) -> None:
        """Halve every count, so an entry not accessed lately sinks to 0.

        Halving keeps the relative order of entries that are still popular
        while making old popularity worth exponentially less over time.
        """
        for key in self.counts:
            self.counts[key] //= 2
