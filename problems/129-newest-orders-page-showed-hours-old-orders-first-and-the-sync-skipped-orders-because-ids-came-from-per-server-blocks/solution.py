"""Order "newest first" and sync cursors by time, not by block-allocated ids.

Every app server reserves a block of 1,000 order ids from a central allocator
(the hi/lo pattern), so ids are unique without a database round trip per order.
But ids from different servers are not in time order: a server that reserved a
later block hands out bigger ids than another server's newer orders. The "latest
orders" page sorted by id showed old orders first, and a partner sync that asked
for "orders with id > last id seen" skipped orders for good. This module sorts
and paginates by the composite key (created_at, id) instead, and the sync only
hands out orders old enough that no earlier order can still appear.
"""
from __future__ import annotations

from dataclasses import dataclass

BLOCK_SIZE = 1_000
# Orders get created_at when their transaction starts but become visible only
# when it commits, a moment later. The sync never hands out orders younger than
# this, so every order of a given second is visible before the cursor passes it.
SETTLE_SECONDS = 5


class IdBlockAllocator:
    """Central allocator: hands out whole blocks of ids, one call per block."""

    def __init__(self, block_size: int = BLOCK_SIZE) -> None:
        self.block_size = block_size
        self.next_block_start = 1

    def reserve_block(self) -> range:
        start = self.next_block_start
        self.next_block_start += self.block_size
        return range(start, start + self.block_size)


class AppServer:
    """An app server that assigns ids from its own reserved block."""

    def __init__(self, name: str, allocator: IdBlockAllocator) -> None:
        self.name = name
        self.allocator = allocator
        self.remaining_ids: list[int] = []

    def next_id(self) -> int:
        # Only ask the allocator when the block is used up: that is the point
        # of blocks, and also why ids from two servers interleave badly.
        if not self.remaining_ids:
            self.remaining_ids = list(self.allocator.reserve_block())
        return self.remaining_ids.pop(0)


@dataclass(frozen=True)
class Order:
    order_id: int
    created_at: int      # seconds since the shop opened, from the database clock
    server: str


Cursor = tuple[int, int]   # (created_at, order_id) of the last order seen


def sort_key(order: Order) -> Cursor:
    """Time first; the id only breaks ties between orders in the same second."""
    return (order.created_at, order.order_id)


def naive_latest(orders: list[Order], limit: int) -> list[Order]:
    """Original "latest orders" page: biggest id first."""
    return sorted(orders, key=lambda order: order.order_id, reverse=True)[:limit]


def naive_sync_since(orders: list[Order], last_seen_id: int) -> list[Order]:
    """Original partner sync: every order with an id above the last one seen."""
    found = [order for order in orders if order.order_id > last_seen_id]
    return sorted(found, key=lambda order: order.order_id)


def latest(orders: list[Order], limit: int, before: Cursor | None = None) -> list[Order]:
    """One page of orders, newest first, strictly older than `before` if given."""
    candidates = []
    for order in orders:
        if before is None or sort_key(order) < before:
            candidates.append(order)
    candidates.sort(key=sort_key, reverse=True)
    return candidates[:limit]


def sync_since(orders: list[Order], cursor: Cursor | None, now: int,
               settle_seconds: int = SETTLE_SECONDS) -> list[Order]:
    """Every settled order after `cursor` in (created_at, id) order, oldest first.

    Ids are not in time order even within one second, so an order with a
    smaller id can still appear in a second the cursor has reached. Holding
    back the last `settle_seconds` makes sure a second is complete first.
    """
    newest_allowed = now - settle_seconds
    found = []
    for order in orders:
        is_new = cursor is None or sort_key(order) > cursor
        if is_new and order.created_at <= newest_allowed:
            found.append(order)
    found.sort(key=sort_key)
    return found


def cursor_after(page: list[Order], previous: Cursor | None) -> Cursor | None:
    """The cursor to send next time: the last order delivered, or the old one."""
    if not page:
        return previous
    return sort_key(page[-1])
