"""Idempotency keys stopped working once the payment API ran on 4 nodes.

Each API node kept seen idempotency keys in its own in-process dict. On a
single node that deduplicated client retries. Behind a round-robin load
balancer, the retry usually landed on a *different* node, which had never
seen the key, so the card was charged again.

The fix moves idempotency records into one shared store with an atomic
"insert if absent" (like Redis SET NX or a unique-key INSERT). The first
request for a key reserves it; a concurrent duplicate sees "in progress"
and gets a 409; a later duplicate gets the stored response.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from itertools import cycle

STATUS_IN_PROGRESS = "in_progress"
STATUS_DONE = "done"


@dataclass
class PaymentProvider:
    """Counts real charges; this is what the customer's bank statement sees."""
    charges: list[tuple[str, int]] = field(default_factory=list)

    def charge(self, card: str, amount_cents: int) -> str:
        self.charges.append((card, amount_cents))
        return f"charge-{len(self.charges)}"


@dataclass(frozen=True)
class PaymentRequest:
    idempotency_key: str
    card: str
    amount_cents: int


@dataclass(frozen=True)
class PaymentResponse:
    status_code: int
    charge_id: str | None


class NaiveNode:
    """Original API node: remembers keys in local memory only."""

    def __init__(self, provider: PaymentProvider) -> None:
        self.provider = provider
        self.seen: dict[str, PaymentResponse] = {}

    def handle(self, request: PaymentRequest) -> PaymentResponse:
        if request.idempotency_key in self.seen:
            return self.seen[request.idempotency_key]
        charge_id = self.provider.charge(request.card, request.amount_cents)
        response = PaymentResponse(201, charge_id)
        self.seen[request.idempotency_key] = response
        return response


@dataclass
class IdempotencyRecord:
    status: str
    response: PaymentResponse | None = None


class SharedIdempotencyStore:
    """One store for all nodes, with an atomic reserve (insert-if-absent)."""

    def __init__(self) -> None:
        self._records: dict[str, IdempotencyRecord] = {}
        # WHY: stands in for the store's own atomicity (SET NX / unique index).
        self._lock = threading.Lock()

    def reserve(self, key: str) -> IdempotencyRecord | None:
        """Claim ``key``. Returns None if we won, else the existing record."""
        with self._lock:
            existing = self._records.get(key)
            if existing is not None:
                return existing
            self._records[key] = IdempotencyRecord(STATUS_IN_PROGRESS)
            return None

    def complete(self, key: str, response: PaymentResponse) -> None:
        with self._lock:
            self._records[key] = IdempotencyRecord(STATUS_DONE, response)

    def release(self, key: str) -> None:
        """Forget a key whose request failed before charging, so it can be retried."""
        with self._lock:
            self._records.pop(key, None)


class SharedStoreNode:
    """Fixed API node: every node consults the same idempotency store."""

    def __init__(self, provider: PaymentProvider, store: SharedIdempotencyStore) -> None:
        self.provider = provider
        self.store = store

    def handle(self, request: PaymentRequest) -> PaymentResponse:
        existing = self.store.reserve(request.idempotency_key)
        if existing is not None:
            return self._replay(existing)
        try:
            charge_id = self.provider.charge(request.card, request.amount_cents)
        except Exception:
            # WHY: nothing was charged, so let the client's retry try again.
            self.store.release(request.idempotency_key)
            raise
        response = PaymentResponse(201, charge_id)
        self.store.complete(request.idempotency_key, response)
        return response

    def _replay(self, record: IdempotencyRecord) -> PaymentResponse:
        """Answer a duplicate without charging again."""
        if record.status == STATUS_IN_PROGRESS:
            # WHY: the first attempt is still running elsewhere; tell the
            # client to retry later rather than racing it.
            return PaymentResponse(409, None)
        return record.response


class RoundRobinLoadBalancer:
    """Sends each request to the next node in turn, like a default LB."""

    def __init__(self, nodes: list) -> None:
        self._next_node = cycle(nodes)

    def send(self, request: PaymentRequest) -> PaymentResponse:
        return next(self._next_node).handle(request)
