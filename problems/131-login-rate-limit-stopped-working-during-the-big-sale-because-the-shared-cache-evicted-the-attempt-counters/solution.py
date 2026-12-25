"""Keep rate-limit counters out of an evicting cache, so memory pressure cannot reset them.

Login attempts were counted in the same LRU cache that held product pages. During
a big sale, page traffic filled the cache and pushed the attempt counters out;
every evicted counter came back as 0, so an attacker's guesses were never
limited. The fix stores counters in a dedicated store that never evicts a live
counter: it only drops counters whose window has ended, and when it is full it
refuses new logins (fail closed) instead of forgetting old counts.
"""
from __future__ import annotations

from collections import OrderedDict

MAX_ATTEMPTS_PER_WINDOW = 5
WINDOW_SECONDS = 60


class FakeClock:
    def __init__(self) -> None:
        self.now = 0

    def time(self) -> int:
        return self.now

    def advance(self, seconds: int) -> None:
        self.now += seconds


class LruCache:
    """The shared cache: when full, it silently evicts the least recently used key."""

    def __init__(self, capacity: int) -> None:
        self.capacity = capacity
        self.entries: OrderedDict[str, object] = OrderedDict()

    def get(self, key: str) -> object | None:
        if key not in self.entries:
            return None
        self.entries.move_to_end(key)
        return self.entries[key]

    def set(self, key: str, value: object) -> None:
        self.entries[key] = value
        self.entries.move_to_end(key)
        while len(self.entries) > self.capacity:
            self.entries.popitem(last=False)


class NaiveLoginLimiter:
    """Original limiter: a fixed-window counter kept in the shared LRU cache."""

    def __init__(self, cache: LruCache, clock: FakeClock) -> None:
        self.cache = cache
        self.clock = clock

    def allow(self, username: str) -> bool:
        window = self.clock.time() // WINDOW_SECONDS
        key = f"login:{username}:{window}"
        # The bug: an evicted counter reads as None, which looks like 0 attempts.
        attempts = self.cache.get(key) or 0
        if attempts >= MAX_ATTEMPTS_PER_WINDOW:
            return False
        self.cache.set(key, attempts + 1)
        return True


class CounterStore:
    """A store only for counters: entries leave when their window ends, never earlier."""

    def __init__(self, capacity: int, clock: FakeClock) -> None:
        self.capacity = capacity
        self.clock = clock
        self.counters: dict[str, tuple[int, int]] = {}   # key -> (count, expires_at)

    def drop_expired(self) -> None:
        now = self.clock.time()
        for key in list(self.counters):
            if self.counters[key][1] <= now:
                del self.counters[key]

    def increment(self, key: str, expires_at: int) -> int | None:
        """Add one to a counter; return the new count, or None if the store is full."""
        if key not in self.counters and len(self.counters) >= self.capacity:
            self.drop_expired()
            if len(self.counters) >= self.capacity:
                return None
        count, _ = self.counters.get(key, (0, expires_at))
        self.counters[key] = (count + 1, expires_at)
        return count + 1


class LoginLimiter:
    """Fixed-window login limiter on the dedicated counter store."""

    def __init__(self, store: CounterStore, clock: FakeClock) -> None:
        self.store = store
        self.clock = clock

    def allow(self, username: str) -> bool:
        window = self.clock.time() // WINDOW_SECONDS
        expires_at = (window + 1) * WINDOW_SECONDS
        count = self.store.increment(f"login:{username}:{window}", expires_at)
        if count is None:
            # Out of counter space: refusing is safer than forgetting counts.
            return False
        return count <= MAX_ATTEMPTS_PER_WINDOW
