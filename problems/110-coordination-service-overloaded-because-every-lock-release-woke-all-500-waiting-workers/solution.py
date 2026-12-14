"""Distributed lock that wakes only the next waiter, not every waiter.

The workers queued for a lock in a ZooKeeper-style coordination service by
creating sequential nodes, and every waiter watched the whole list of lock
nodes. Each release therefore woke every waiter, and each one re-read the
list only to find it still was not first: N waiters cause about N*N/2
notifications and reads (the "herd effect"), which overloaded the service.
The fix has each waiter watch only the node just ahead of it, so a release
wakes exactly one client, and a waiter whose predecessor vanished re-checks
its position instead of assuming it holds the lock.
"""
from __future__ import annotations

from collections import deque
from typing import Callable

Callback = Callable[[], None]
SEQUENCE_DIGITS = 10  # zero-padded so lock node names sort in creation order


class CoordinationStore:
    """In-memory stand-in for a coordination service such as ZooKeeper.

    Watches are one-shot, like ZooKeeper's: they fire once and must be set again.
    Notifications are queued and delivered by run_until_idle(), so tests are
    deterministic and every notification and read can be counted.
    """

    def __init__(self) -> None:
        # Kept sorted: names are created in increasing order, so append keeps order.
        self.lock_nodes: list[str] = []
        self.next_sequence = 0
        self.children_watchers: list[Callback] = []
        self.node_watchers: dict[str, list[Callback]] = {}
        self.pending: deque[Callback] = deque()
        self.notifications_sent = 0
        self.list_reads = 0

    def create_sequential(self) -> str:
        """Create a lock node named with the next sequence number."""
        name = f"lock-{self.next_sequence:0{SEQUENCE_DIGITS}d}"
        self.next_sequence += 1
        self.lock_nodes.append(name)
        self._fire_children_watchers()
        return name

    def delete(self, name: str) -> None:
        """Remove a lock node (release, or the client's session expired)."""
        if name in self.lock_nodes:
            self.lock_nodes.remove(name)
        self._fire_children_watchers()
        for callback in self.node_watchers.pop(name, []):
            self._notify(callback)

    def list_children(self) -> list[str]:
        """Sorted lock nodes. Each call is a read the service must serve."""
        self.list_reads += 1
        return list(self.lock_nodes)

    def watch_children(self, callback: Callback) -> None:
        """Call back once on the next change to the set of lock nodes."""
        self.children_watchers.append(callback)

    def watch_node(self, name: str, callback: Callback) -> bool:
        """Call back once when `name` is deleted. False if it is already gone."""
        if name not in self.lock_nodes:
            return False
        self.node_watchers.setdefault(name, []).append(callback)
        return True

    def run_until_idle(self) -> None:
        """Deliver queued notifications until nothing is left to deliver."""
        while self.pending:
            self.pending.popleft()()

    def _fire_children_watchers(self) -> None:
        """Queue every list watcher once; they must re-register to hear more."""
        watchers, self.children_watchers = self.children_watchers, []
        for callback in watchers:
            self._notify(callback)

    def _notify(self, callback: Callback) -> None:
        """Queue one notification; each costs the service a network message."""
        self.notifications_sent += 1
        self.pending.append(callback)


class LockClient:
    """Shared parts of both lock recipes: queue up, hold, release."""

    def __init__(self, store: CoordinationStore, on_acquired: Callable[["LockClient"], None]) -> None:
        self.store = store
        self.on_acquired = on_acquired
        self.node: str | None = None
        self.holding = False

    def request(self) -> None:
        """Join the queue by creating a sequential node, then check our turn."""
        self.node = self.store.create_sequential()
        self.check_turn()

    def release(self) -> None:
        """Give up the lock (or our place in the queue)."""
        self.holding = False
        if self.node is not None:
            self.store.delete(self.node)
            self.node = None

    def check_turn(self) -> None:
        """Take the lock if it is our turn, otherwise set a watch and wait."""
        raise NotImplementedError

    def _acquire(self) -> None:
        """Mark the lock as ours and tell the worker it may start."""
        self.holding = True
        self.on_acquired(self)


class NaiveHerdLockClient(LockClient):
    """Original recipe: every waiter watches the whole list of lock nodes."""

    def check_turn(self) -> None:
        if self.node is None or self.holding:
            return  # a stale notification after we already got or gave up the lock
        children = self.store.list_children()
        if children[0] == self.node:
            self._acquire()
            return
        # Any change to the list wakes us, although only the first node matters.
        self.store.watch_children(self.check_turn)


class PredecessorWatchLockClient(LockClient):
    """Fix: watch only the node immediately ahead of ours."""

    def check_turn(self) -> None:
        if self.node is None or self.holding:
            return
        children = self.store.list_children()
        position = children.index(self.node)
        if position == 0:
            self._acquire()
            return
        predecessor = children[position - 1]
        # If the predecessor vanished between the read and the watch, look again
        # rather than waiting for a deletion that already happened.
        if not self.store.watch_node(predecessor, self.check_turn):
            self.check_turn()


def run_lock_round(client_class: type[LockClient], worker_count: int) -> tuple[CoordinationStore, list[int]]:
    """Every worker takes the lock once, works, and releases it.

    Returns the store (for its counters) and the order in which workers got
    the lock. Raises AssertionError if two workers ever hold it at once.
    """
    store = CoordinationStore()
    acquired_order: list[int] = []
    clients: list[LockClient] = []

    def on_acquired(client: LockClient) -> None:
        holders = [other for other in clients if other.holding]
        assert len(holders) == 1, "two workers held the lock at once"
        acquired_order.append(clients.index(client))
        # The work itself is instant here; release on the next delivery.
        store.pending.append(client.release)

    for _ in range(worker_count):
        clients.append(client_class(store, on_acquired))
    for client in clients:
        client.request()
    store.run_until_idle()
    return store, acquired_order
