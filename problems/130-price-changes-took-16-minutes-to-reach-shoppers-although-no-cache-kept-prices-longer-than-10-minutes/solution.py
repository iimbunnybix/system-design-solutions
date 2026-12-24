"""Stop stacked caches from adding their TTLs together.

A shop's prices pass through three caches: the app's in-memory cache (600 s),
the CDN (300 s) and the shopper's browser (60 s). Each one, on a miss, fetched
from the layer below and kept the answer for its own full TTL, counted from the
moment it fetched. A value that was already 599 s old in the app cache therefore
started a fresh 300 s at the CDN and then a fresh 60 s in the browser, so a price
change could take up to the sum of the TTLs to reach shoppers. The fix passes the
time the value left the origin down with it (like the HTTP Age header), and every
layer expires the value at origin time + its own TTL.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

APP_CACHE_TTL_SECONDS = 600
CDN_TTL_SECONDS = 300
BROWSER_TTL_SECONDS = 60

# Order in which requests that arrive in the same second are handled.
APP_REQUEST, CDN_REQUEST, SHOPPER_REQUEST = 0, 1, 2


@dataclass(frozen=True)
class Fetched:
    price: int
    origin_time: int     # when this value was read from the database


class Source(Protocol):
    def get(self, now: int) -> Fetched: ...


class PriceDatabase:
    """The origin: always returns the current price."""

    def __init__(self, price: int) -> None:
        self.price = price

    def get(self, now: int) -> Fetched:
        return Fetched(self.price, origin_time=now)


class NaiveCacheLayer:
    """Original cache: keeps every fetched value for a full TTL from fetch time."""

    def __init__(self, ttl: int, upstream: Source) -> None:
        self.ttl = ttl
        self.upstream = upstream
        self.entry: Fetched | None = None
        self.expires_at = 0

    def get(self, now: int) -> Fetched:
        if self.entry is not None and now < self.expires_at:
            return self.entry
        self.entry = self.upstream.get(now)
        # The bug: the clock restarts here, however old the value already is.
        self.expires_at = now + self.ttl
        return self.entry


class AgeAwareCacheLayer:
    """Fixed cache: a value expires at origin_time + ttl, whichever layer fetched it."""

    def __init__(self, ttl: int, upstream: Source) -> None:
        self.ttl = ttl
        self.upstream = upstream
        self.entry: Fetched | None = None

    def is_fresh(self, entry: Fetched, now: int) -> bool:
        return now < entry.origin_time + self.ttl

    def get(self, now: int) -> Fetched:
        if self.entry is not None and self.is_fresh(self.entry, now):
            return self.entry
        fetched = self.upstream.get(now)
        # A value already older than our TTL (the layer below keeps things
        # longer) is passed on for this request but not stored.
        if self.is_fresh(fetched, now):
            self.entry = fetched
        else:
            self.entry = None
        return fetched


@dataclass(frozen=True)
class Traffic:
    """Who asks for the price, and when.

    app_requests: other CDN edges asking the app cache directly.
    cdn_requests: other shoppers (empty browser caches) asking the CDN.
    shopper_requests: the shopper we watch, asking through their browser.
    """
    app_requests: list[int]
    cdn_requests: list[int]
    shopper_requests: list[int]


def build_layers(database: PriceDatabase, age_aware: bool,
                 ttls: tuple[int, int, int]) -> list[Source]:
    """[app cache, CDN, browser], each fetching from the one before it."""
    layers: list[Source] = []
    upstream: Source = database
    for ttl in ttls:
        if age_aware:
            layer: Source = AgeAwareCacheLayer(ttl, upstream)
        else:
            layer = NaiveCacheLayer(ttl, upstream)
        layers.append(layer)
        upstream = layer
    return layers


def longest_stale_view(traffic: Traffic, change_at: int, age_aware: bool,
                       ttls: tuple[int, int, int] = (APP_CACHE_TTL_SECONDS,
                                                     CDN_TTL_SECONDS,
                                                     BROWSER_TTL_SECONDS),
                       old_price: int = 100, new_price: int = 90) -> int:
    """Seconds after the price change that the shopper was last shown the old price.

    Returns 0 if the shopper never saw the old price after the change.
    """
    database = PriceDatabase(old_price)
    app_cache, cdn, browser = build_layers(database, age_aware, ttls)
    # Process requests in time order; inner layers first within one second.
    events = []
    for moment in traffic.app_requests:
        events.append((moment, APP_REQUEST, app_cache))
    for moment in traffic.cdn_requests:
        events.append((moment, CDN_REQUEST, cdn))
    for moment in traffic.shopper_requests:
        events.append((moment, SHOPPER_REQUEST, browser))
    events.sort(key=lambda event: (event[0], event[1]))

    longest = 0
    for moment, request_kind, layer in events:
        if moment >= change_at:
            database.price = new_price
        price = layer.get(moment).price
        is_shopper = request_kind == SHOPPER_REQUEST
        if is_shopper and moment >= change_at and price == old_price:
            longest = max(longest, moment - change_at)
    return longest
