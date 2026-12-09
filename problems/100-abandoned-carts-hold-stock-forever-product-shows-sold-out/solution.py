"""Abandoned carts holding stock forever: reservation leases.

Adding a limited item to the cart reserved a unit so checkout could not
oversell, but reservations never expired. Most shoppers abandon their carts,
so their units stayed reserved for good, and the product page showed
"sold out" while most of the stock was sitting in dead carts.

The fix makes every reservation a lease: it expires after a TTL unless the
shopper shows checkout activity, which extends it. Expired leases are
released lazily whenever stock is read and by a periodic sweeper, so stock
returns to sale without any cleanup job being critical for correctness.
"""
from __future__ import annotations

import random
from dataclasses import dataclass

MINUTE_S = 60
RESERVATION_TTL_S = 15 * MINUTE_S


class SoldOut(Exception):
    """Not enough unreserved stock for this reservation."""


class ReservationExpired(Exception):
    """The cart's lease ran out; the shopper must add the item again."""


class FakeClock:
    """Manually advanced clock in seconds."""

    def __init__(self) -> None:
        self.now = 0.0

    def advance_to(self, when: float) -> None:
        """Move time forward to ``when``."""
        self.now = max(self.now, when)


class NaiveInventory:
    """Original: a reservation lives until checkout, forever if abandoned."""

    def __init__(self, stock: int) -> None:
        self.stock = stock
        self.sold = 0
        self.reserved: dict[str, int] = {}

    def available(self) -> int:
        """Units that can still be added to a cart."""
        return self.stock - self.sold - sum(self.reserved.values())

    def reserve(self, cart_id: str, quantity: int) -> None:
        """Hold units for a cart, or raise SoldOut."""
        if quantity > self.available():
            raise SoldOut(cart_id)
        self.reserved[cart_id] = self.reserved.get(cart_id, 0) + quantity

    def checkout(self, cart_id: str) -> int:
        """Turn the cart's reservation into a sale; returns units sold."""
        quantity = self.reserved.pop(cart_id)
        self.sold += quantity
        return quantity


@dataclass
class Lease:
    """Units held for one cart until ``expires_at``."""

    quantity: int
    expires_at: float


class LeasedInventory:
    """Fix: reservations are leases that expire unless renewed."""

    def __init__(self, stock: int, clock: FakeClock,
                 ttl_s: float = RESERVATION_TTL_S) -> None:
        self.stock = stock
        self.clock = clock
        self.ttl_s = ttl_s
        self.sold = 0
        self.leases: dict[str, Lease] = {}

    def available(self) -> int:
        """Units that can still be added to a cart (after dropping dead leases)."""
        # Releasing on read means a late or failed sweeper never shows
        # shoppers a false "sold out".
        self.release_expired()
        held = 0
        for lease in self.leases.values():
            held += lease.quantity
        return self.stock - self.sold - held

    def reserve(self, cart_id: str, quantity: int) -> None:
        """Hold units for a cart for one TTL, or raise SoldOut."""
        if quantity > self.available():
            raise SoldOut(cart_id)
        existing = self.leases.get(cart_id)
        already_held = existing.quantity if existing else 0
        self.leases[cart_id] = Lease(already_held + quantity, self.clock.now + self.ttl_s)

    def touch(self, cart_id: str) -> None:
        """Checkout activity (address, payment page) extends the lease."""
        lease = self._live_lease(cart_id)
        lease.expires_at = self.clock.now + self.ttl_s

    def checkout(self, cart_id: str) -> int:
        """Turn a live lease into a sale; raises ReservationExpired if too late."""
        lease = self._live_lease(cart_id)
        del self.leases[cart_id]
        self.sold += lease.quantity
        return lease.quantity

    def release_expired(self) -> int:
        """Drop every expired lease (the sweeper calls this); returns how many."""
        expired = []
        for cart_id, lease in self.leases.items():
            if self._is_expired(lease):
                expired.append(cart_id)
        for cart_id in expired:
            del self.leases[cart_id]
        return len(expired)

    def _is_expired(self, lease: Lease) -> bool:
        """A lease is dead from its expiry instant onwards."""
        return self.clock.now >= lease.expires_at

    def _live_lease(self, cart_id: str) -> Lease:
        """The cart's lease, or ReservationExpired if missing or dead."""
        lease = self.leases.get(cart_id)
        if lease is None or self._is_expired(lease):
            self.leases.pop(cart_id, None)
            raise ReservationExpired(cart_id)
        return lease


def plan_shoppers(shopper_count: int, duration_s: float, buy_share: float,
                  seed: int) -> list[tuple[float, str, str]]:
    """Events (time, kind, cart_id): every shopper adds one unit at a random time.

    A ``buy_share`` of them check out 1-10 minutes later; the rest abandon.
    """
    rng = random.Random(seed)
    events = []
    for index in range(shopper_count):
        cart_id = f"cart-{index}"
        added_at = rng.uniform(0, duration_s)
        events.append((added_at, "add", cart_id))
        if rng.random() < buy_share:
            pays_at = added_at + rng.uniform(1 * MINUTE_S, 10 * MINUTE_S)
            events.append((pays_at, "checkout", cart_id))
    # Replay in time order, as the shop would see them.
    events.sort()
    return events


def simulate(inventory: NaiveInventory | LeasedInventory, clock: FakeClock,
             events: list[tuple[float, str, str]]) -> dict[str, int]:
    """Replay the events and count sales and "sold out" rejections."""
    in_cart: set[str] = set()
    sold_out_rejections = 0
    for when, kind, cart_id in events:
        clock.advance_to(when)
        if kind == "add":
            try:
                inventory.reserve(cart_id, 1)
                in_cart.add(cart_id)
            except SoldOut:
                sold_out_rejections += 1
        elif cart_id in in_cart:
            inventory.checkout(cart_id)
    return {"sold": inventory.sold, "sold_out_rejections": sold_out_rejections,
            "available_at_end": inventory.available()}
