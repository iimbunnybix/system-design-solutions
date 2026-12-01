"""Release a distributed lock only if you still own it.

The nightly invoice job is guarded by a Redis-style lock: a key with a TTL.
The original code released it with an unconditional DELETE. When worker A
paused (a long GC pause) past the TTL, the key expired and worker B took the
lock; A then woke up, finished and deleted *B's* lock, so worker C got in
and B and C billed customers at the same time. The fix stores a unique
random owner token in the key and releases/extends with an atomic
compare-and-delete inside the store (what a Lua script does in Redis).
"""
from __future__ import annotations

import math
import random
import threading
from dataclasses import dataclass
from typing import Optional

TOKEN_BITS = 128              # random enough that two acquirers never collide
NAIVE_LOCK_VALUE = "locked"   # the original code stored the same value for everyone


class FakeClock:
    """A manual clock so tests control time exactly (seconds)."""

    def __init__(self, start: float = 0.0) -> None:
        self.now = start

    def advance(self, seconds: float) -> None:
        """Move time forward; a GC pause is just time passing without the worker acting."""
        if seconds < 0:
            raise ValueError("time cannot go backwards")
        self.now += seconds


@dataclass
class _Entry:
    value: str
    expires_at: float


class SharedStore:
    """A tiny key/value store with TTLs, like Redis.

    Every method holds ``self._mutex`` for its whole body, so each one is
    atomic. That mimics Redis running a command (or a Lua script) without
    interleaving other clients.
    """

    def __init__(self, clock: FakeClock) -> None:
        self._clock = clock
        self._data: dict[str, _Entry] = {}
        self._mutex = threading.Lock()

    def _live_entry(self, key: str) -> Optional[_Entry]:
        """Return the entry if it has not expired; drop it if it has."""
        entry = self._data.get(key)
        if entry is not None and entry.expires_at <= self._clock.now:
            del self._data[key]
            return None
        return entry

    def set_if_absent(self, key: str, value: str, ttl_seconds: float) -> bool:
        """SET key value NX PX ttl: store only if no live value exists."""
        with self._mutex:
            if self._live_entry(key) is not None:
                return False
            self._data[key] = _Entry(value, self._clock.now + ttl_seconds)
            return True

    def get(self, key: str) -> Optional[str]:
        """Current live value, or None."""
        with self._mutex:
            entry = self._live_entry(key)
            return entry.value if entry else None

    def delete(self, key: str) -> None:
        """DEL key: removes whatever is there, whoever wrote it."""
        with self._mutex:
            self._data.pop(key, None)

    def delete_if_value(self, key: str, expected: str) -> bool:
        """Atomic compare-and-delete (the Lua script): delete only if value == expected."""
        with self._mutex:
            entry = self._live_entry(key)
            if entry is None or entry.value != expected:
                return False
            del self._data[key]
            return True

    def expire_if_value(self, key: str, expected: str, ttl_seconds: float) -> bool:
        """Atomic compare-and-extend: reset the TTL only if value == expected."""
        with self._mutex:
            entry = self._live_entry(key)
            if entry is None or entry.value != expected:
                return False
            entry.expires_at = self._clock.now + ttl_seconds
            return True


def _check_ttl(ttl_seconds: float) -> None:
    """Reject TTLs that would make a lock that never expires or is already expired."""
    if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, (int, float)):
        raise TypeError("ttl_seconds must be a number")
    if not math.isfinite(ttl_seconds) or ttl_seconds <= 0:
        raise ValueError("ttl_seconds must be a positive finite number")


def _check_key(key: str) -> None:
    if not isinstance(key, str) or not key:
        raise ValueError("lock key must be a non-empty string")


# --- original version ----------------------------------------------------
class NaiveLock:
    """The bug: every holder writes the same value and release is a plain DELETE."""

    def __init__(self, store: SharedStore, key: str, ttl_seconds: float) -> None:
        _check_key(key)
        _check_ttl(ttl_seconds)
        self.store, self.key, self.ttl_seconds = store, key, ttl_seconds

    def acquire(self) -> bool:
        """Take the lock if nobody holds it."""
        return self.store.set_if_absent(self.key, NAIVE_LOCK_VALUE, self.ttl_seconds)

    def release(self) -> bool:
        """Delete the key, even if it now belongs to another worker."""
        self.store.delete(self.key)
        return True


# --- fixed version -------------------------------------------------------
class OwnedLock:
    """A lock whose key holds this holder's random token; only the owner may release."""

    def __init__(self, store: SharedStore, key: str, ttl_seconds: float,
                 rng: random.Random) -> None:
        _check_key(key)
        _check_ttl(ttl_seconds)
        self.store, self.key, self.ttl_seconds = store, key, ttl_seconds
        self._rng = rng
        self.token: Optional[str] = None

    def acquire(self) -> bool:
        """Take the lock with a fresh token so this acquisition is distinguishable."""
        # WHY a new token per acquire: a token reused across acquisitions
        # would let a stale release from an earlier run delete a later one.
        token = format(self._rng.getrandbits(TOKEN_BITS), "032x")
        if self.store.set_if_absent(self.key, token, self.ttl_seconds):
            self.token = token
            return True
        return False

    def release(self) -> bool:
        """Delete the key only if it still holds our token; False means we had lost it."""
        if self.token is None:
            return False
        released = self.store.delete_if_value(self.key, self.token)
        self.token = None
        return released

    def extend(self, ttl_seconds: float) -> bool:
        """Push the expiry out, but only while we still own the lock."""
        _check_ttl(ttl_seconds)
        if self.token is None:
            return False
        return self.store.expire_if_value(self.key, self.token, ttl_seconds)


# --- simulation ----------------------------------------------------------
LOCK_KEY = "lock:nightly-invoices"
LOCK_TTL_SECONDS = 30.0
GC_PAUSE_SECONDS = 40.0


def simulate_invoice_night(use_owned_lock: bool, seed: int = 7) -> list[str]:
    """Replay the incident; return the workers that got the lock and ran the job.

    t=0 A acquires and starts. A pauses for 40 s, so at t=30 the key expires.
    t=31 B acquires and starts (B's job takes longer than the rest of the
    night). t=40 A wakes, finishes and releases. t=41 C tries to acquire.
    """
    clock = FakeClock()
    store = SharedStore(clock)
    rng = random.Random(seed)
    workers = {}
    for name in ("A", "B", "C"):
        if use_owned_lock:
            workers[name] = OwnedLock(store, LOCK_KEY, LOCK_TTL_SECONDS, rng)
        else:
            workers[name] = NaiveLock(store, LOCK_KEY, LOCK_TTL_SECONDS)
    ran_job = []
    if workers["A"].acquire():
        ran_job.append("A")
    clock.advance(LOCK_TTL_SECONDS + 1)
    if workers["B"].acquire():
        ran_job.append("B")
    clock.advance(GC_PAUSE_SECONDS - LOCK_TTL_SECONDS - 1)
    workers["A"].release()
    clock.advance(1)
    if workers["C"].acquire():
        ran_job.append("C")
    return ran_job
