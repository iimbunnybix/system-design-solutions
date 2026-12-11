"""Acting on results from an asynchronously maintained secondary index.

Orders live in a primary table keyed by order id. Dispatch finds work through
a global secondary index on status, which the database updates asynchronously
from the primary table, usually within milliseconds but sometimes seconds
behind. Dispatch trusted the index: it sent couriers to every order the index
listed as READY, including orders already cancelled or already assigned, and
two dispatchers reading the same stale index both assigned a courier.

The fix treats index results as candidates only: it re-reads each order from
the primary table (strongly consistent), keeps the ones that still match,
and assigns with a conditional write (status must still be READY), so even
two dispatchers racing cannot both win.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

READY = "READY"
ASSIGNED = "ASSIGNED"
CANCELLED = "CANCELLED"


@dataclass
class Order:
    order_id: str
    status: str
    courier: str | None = None


class OrderStore:
    """Primary table plus a status index that lags behind it."""

    def __init__(self) -> None:
        self.primary: dict[str, Order] = {}
        self.status_index: dict[str, set[str]] = {}
        self.pending_index_updates: deque[tuple[str, str | None, str]] = deque()

    def put(self, order_id: str, status: str) -> None:
        """Write the primary row; the index learns about it later."""
        old = self.primary.get(order_id)
        old_status = old.status if old else None
        self.primary[order_id] = Order(order_id, status, old.courier if old else None)
        self.pending_index_updates.append((order_id, old_status, status))

    def replicate_index(self, max_updates: int | None = None) -> None:
        """Apply queued changes to the index (the async replication step)."""
        applied = 0
        while self.pending_index_updates and (max_updates is None or applied < max_updates):
            order_id, old_status, new_status = self.pending_index_updates.popleft()
            if old_status is not None:
                self.status_index.get(old_status, set()).discard(order_id)
            self.status_index.setdefault(new_status, set()).add(order_id)
            applied += 1

    def query_index(self, status: str) -> list[str]:
        """Eventually consistent read: may include rows that no longer match."""
        return sorted(self.status_index.get(status, set()))

    def get(self, order_id: str) -> Order:
        """Strongly consistent read of the primary row."""
        return self.primary[order_id]

    def assign_if_ready(self, order_id: str, courier: str) -> bool:
        """Conditional write: succeeds only if the order is still READY."""
        order = self.primary[order_id]
        if order.status != READY:
            return False
        self.put(order_id, ASSIGNED)
        self.primary[order_id].courier = courier
        return True


def naive_dispatch(store: OrderStore, couriers: list[str]) -> dict[str, str]:
    """Original: trust the index and assign with an unconditional write."""
    assignments = {}
    for order_id, courier in zip(store.query_index(READY), couriers):
        store.put(order_id, ASSIGNED)
        store.primary[order_id].courier = courier
        assignments[order_id] = courier
    return assignments


def still_ready_orders(store: OrderStore) -> list[str]:
    """Index gives candidates; the primary table decides."""
    confirmed = []
    for order_id in store.query_index(READY):
        if store.get(order_id).status == READY:
            confirmed.append(order_id)
    return confirmed


def dispatch(store: OrderStore, couriers: list[str]) -> dict[str, str]:
    """Fixed: re-check each candidate and assign only with a conditional write."""
    assignments = {}
    available = list(couriers)
    for order_id in still_ready_orders(store):
        if not available:
            break
        # The re-check can still race with a cancel or another dispatcher;
        # the conditional write is what makes the assignment safe.
        if store.assign_if_ready(order_id, available[0]):
            assignments[order_id] = available.pop(0)
    return assignments
