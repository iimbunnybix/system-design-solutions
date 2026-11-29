"""Login by email got slower as shards were added: every lookup hit every shard.

Users are sharded by user_id, but login looks users up by email. With no
way to know which shard holds an email, the service asked all shards and
waited for the slowest. Tail latency of one request became the worst of
N shard calls, so a rare slow shard response (1%) turned into a common
slow login, and every login added load to every shard.

The fix keeps a global secondary index (email -> user_id) that is itself
sharded by email. A lookup is two point reads: one index shard, then the
one user shard. Reads verify the user row, so a stale index entry can
never return the wrong user.
"""
from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass

FAST_CALL_MS = 5.0
SLOW_CALL_MS = 200.0
SLOW_CALL_PROBABILITY = 0.01


@dataclass(frozen=True)
class User:
    user_id: int
    email: str


def stable_shard(key: str, shard_count: int) -> int:
    """Deterministic shard number (Python's hash() differs per process)."""
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") % shard_count


class Shard:
    """One database shard; each call has a small chance of being slow."""

    def __init__(self, generator: random.Random) -> None:
        self.rows: dict[object, object] = {}
        self.calls = 0
        self._generator = generator

    def call_latency_ms(self) -> float:
        """Record one call and return how long it took."""
        self.calls += 1
        if self._generator.random() < SLOW_CALL_PROBABILITY:
            return SLOW_CALL_MS
        return FAST_CALL_MS


class ShardedUserStore:
    """Users sharded by user_id, plus an email index sharded by email."""

    def __init__(self, shard_count: int, seed: int) -> None:
        generator = random.Random(seed)
        self.user_shards = [Shard(generator) for _ in range(shard_count)]
        self.index_shards = [Shard(generator) for _ in range(shard_count)]

    def user_shard_for(self, user_id: int) -> Shard:
        return self.user_shards[stable_shard(str(user_id), len(self.user_shards))]

    def index_shard_for(self, email: str) -> Shard:
        return self.index_shards[stable_shard(email.lower(), len(self.index_shards))]

    def add_user(self, user: User) -> None:
        """Write the user row first, then the index entry pointing at it."""
        # WHY: if we crash between the two writes, the index is merely
        # missing an entry (fixable by a backfill), never pointing at nothing.
        self.user_shard_for(user.user_id).rows[user.user_id] = user
        self.index_shard_for(user.email).rows[user.email.lower()] = user.user_id


def naive_find_by_email(store: ShardedUserStore, email: str) -> tuple[User | None, float]:
    """Original: ask every user shard in parallel; wait for the slowest."""
    found = None
    slowest_ms = 0.0
    for shard in store.user_shards:
        slowest_ms = max(slowest_ms, shard.call_latency_ms())
        for row in shard.rows.values():
            if row.email.lower() == email.lower():
                found = row
    return found, slowest_ms


def find_by_email(store: ShardedUserStore, email: str) -> tuple[User | None, float]:
    """Fixed: one index read, then one user-shard read (sequential)."""
    index_shard = store.index_shard_for(email)
    elapsed_ms = index_shard.call_latency_ms()
    user_id = index_shard.rows.get(email.lower())
    if user_id is None:
        return None, elapsed_ms
    user_shard = store.user_shard_for(user_id)
    elapsed_ms += user_shard.call_latency_ms()
    user = user_shard.rows.get(user_id)
    # WHY: the index is updated separately, so it can lag (e.g. after an
    # email change). Trust only the user row itself.
    if user is None or user.email.lower() != email.lower():
        return None, elapsed_ms
    return user, elapsed_ms


def percentile(values: list[float], fraction: float) -> float:
    """Nearest-rank percentile."""
    ordered = sorted(values)
    rank = max(1, round(fraction * len(ordered)))
    return ordered[rank - 1]
