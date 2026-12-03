"""Tiered caching: an origin shield between CDN edges and the origin.

A streaming site serves thumbnails and manifests through a CDN with 40 edge
locations (POPs) and a 60-second TTL. Every POP caches on its own, so each
popular object is fetched from the origin by up to 40 POPs per TTL, and the
origin's load grows with the number of POPs instead of with the number of
objects. When the CDN added POPs, origin traffic rose and the origin had to
be scaled up, although the content had not changed.

The fix routes edge misses to one shield cache. Only the shield talks to the
origin, so each object is fetched about once per TTL no matter how many POPs
there are. Edges honour the shield copy's remaining freshness (the HTTP
``Age`` header), so adding a tier does not make content staler.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from itertools import accumulate

TTL_SECONDS = 60


@dataclass
class Origin:
    """The application servers; we only count how often they are hit."""

    fetches: int = 0

    def fetch(self, now: int) -> int:
        """Serve a fresh copy and return when it expires."""
        self.fetches += 1
        return now + TTL_SECONDS


@dataclass
class TtlCache:
    """Object -> expiry time. An entry is fresh while now < expiry."""

    expires_at: dict[str, int] = field(default_factory=dict)

    def fresh_until(self, key: str, now: int) -> int | None:
        expiry = self.expires_at.get(key)
        if expiry is None or expiry <= now:
            return None
        return expiry

    def store(self, key: str, expiry: int) -> None:
        self.expires_at[key] = expiry


@dataclass
class Cdn:
    """Edge caches per POP, an optional shield, and the origin behind them."""

    pop_count: int
    origin: Origin = field(default_factory=Origin)
    shield: TtlCache = field(default_factory=TtlCache)
    edges: dict[int, TtlCache] = field(default_factory=dict)
    edge_hits: int = 0
    requests: int = 0

    def edge(self, pop: int) -> TtlCache:
        return self.edges.setdefault(pop, TtlCache())


def naive_request(cdn: Cdn, pop: int, key: str, now: int) -> None:
    """Original setup: a POP that misses goes straight to the origin."""
    cdn.requests += 1
    edge = cdn.edge(pop)
    if edge.fresh_until(key, now) is not None:
        cdn.edge_hits += 1
        return
    edge.store(key, cdn.origin.fetch(now))


def shielded_request(cdn: Cdn, pop: int, key: str, now: int) -> None:
    """Fixed setup: edges miss to the shield; only the shield misses to origin."""
    cdn.requests += 1
    edge = cdn.edge(pop)
    if edge.fresh_until(key, now) is not None:
        cdn.edge_hits += 1
        return
    expiry = cdn.shield.fresh_until(key, now)
    if expiry is None:
        expiry = cdn.origin.fetch(now)
        cdn.shield.store(key, expiry)
    # The edge keeps the copy only as long as the shield's copy is fresh
    # (TTL minus Age). Restarting the TTL here would add staleness per tier.
    edge.store(key, expiry)


def zipf_cumulative_weights(object_count: int, exponent: float = 1.0) -> list[float]:
    """Popularity of object i is proportional to 1 / (i + 1) ** exponent."""
    weights = [1 / (rank + 1) ** exponent for rank in range(object_count)]
    return list(accumulate(weights))


def simulate(handle_request, pop_count: int, object_count: int, seconds: int,
             requests_per_second: int, seed: int) -> Cdn:
    """Replay seeded traffic: Zipf object popularity, users spread evenly over POPs."""
    rng = random.Random(seed)
    cumulative = zipf_cumulative_weights(object_count)
    keys = [f"thumb-{rank}" for rank in range(object_count)]
    cdn = Cdn(pop_count)
    for now in range(seconds):
        for key in rng.choices(keys, cum_weights=cumulative, k=requests_per_second):
            handle_request(cdn, rng.randrange(pop_count), key, now)
    return cdn
