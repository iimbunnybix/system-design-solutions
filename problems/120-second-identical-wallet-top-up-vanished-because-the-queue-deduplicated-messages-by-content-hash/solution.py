"""Deduplicate messages by the action they represent, not by what they contain.

The payments queue dropped any message whose body hash it had seen in the
last 5 minutes, to absorb producer retries. Two real top-ups of the same
amount to the same wallet have identical bodies, so the second was dropped
as a "duplicate": the customer was charged twice but credited once. This
module keeps that content-hash dedup for comparison and fixes it: the
producer gives each user action its own idempotency key, reuses that key on
every retry, and the consumer deduplicates on the key.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from itertools import count
from typing import Callable

DEDUP_WINDOW_SECONDS = 300


@dataclass(frozen=True)
class TopUp:
    wallet_id: str
    amount_cents: int


@dataclass(frozen=True)
class Message:
    body: str
    idempotency_key: str | None = None


def encode(top_up: TopUp) -> str:
    """Stable JSON body for a top-up (sorted keys so equal content hashes equally)."""
    return json.dumps({"wallet_id": top_up.wallet_id, "amount_cents": top_up.amount_cents},
                      sort_keys=True)


class DedupWindow:
    """Remembers keys for DEDUP_WINDOW_SECONDS; answers 'seen recently?'."""

    def __init__(self, window_seconds: int = DEDUP_WINDOW_SECONDS) -> None:
        self.window_seconds = window_seconds
        self.seen_at: dict[str, float] = {}

    def first_time(self, key: str, now: float) -> bool:
        """True (and remember the key) unless it was seen within the window."""
        last_seen = self.seen_at.get(key)
        if last_seen is not None and now - last_seen < self.window_seconds:
            return False
        self.seen_at[key] = now
        return True


@dataclass
class Wallets:
    balances: dict[str, int] = field(default_factory=dict)

    def credit(self, top_up: TopUp) -> None:
        self.balances[top_up.wallet_id] = self.balances.get(top_up.wallet_id, 0) + top_up.amount_cents


def content_key(message: Message) -> str:
    return hashlib.sha256(message.body.encode("utf-8")).hexdigest()


def naive_consume(message: Message, now: float, dedup: DedupWindow, wallets: Wallets) -> bool:
    """Original consumer: same body within 5 minutes means duplicate. Returns True if applied."""
    if not dedup.first_time(content_key(message), now):
        return False
    payload = json.loads(message.body)
    wallets.credit(TopUp(payload["wallet_id"], payload["amount_cents"]))
    return True


def consume(message: Message, now: float, dedup: DedupWindow, wallets: Wallets) -> bool:
    """Fixed consumer: duplicate means 'same idempotency key', nothing else.

    A message without a key is rejected rather than guessed at: treating it
    as unique could double-credit a retry, and hashing it brings the
    original bug back.
    """
    if message.idempotency_key is None:
        raise ValueError("message has no idempotency key")
    if not dedup.first_time(message.idempotency_key, now):
        return False
    payload = json.loads(message.body)
    wallets.credit(TopUp(payload["wallet_id"], payload["amount_cents"]))
    return True


class Producer:
    """Turns user actions into messages; a retry resends the same message."""

    def __init__(self, new_key: Callable[[], str]) -> None:
        self.new_key = new_key

    def message_for_action(self, top_up: TopUp) -> Message:
        """One key per user action, created once, before the first send attempt.

        Retries must resend this exact Message. Creating the key inside the
        send loop would give every retry a new key and defeat dedup.
        """
        return Message(encode(top_up), self.new_key())


def sequential_keys(prefix: str = "topup") -> Callable[[], str]:
    """Deterministic key factory for tests; production would use uuid4()."""
    counter = count(1)

    def next_key() -> str:
        return f"{prefix}-{next(counter)}"

    return next_key
