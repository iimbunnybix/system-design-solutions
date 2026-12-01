"""Spread long-lived WebSocket connections onto servers added during scale-out.

A load balancer only chooses a server when a connection *opens*. WebSocket
connections stay open for hours, so after the gateway fleet grew from 4 to 8
servers the new ones received only the trickle of new connections and the
old 4 stayed near 95% CPU. This module adds a connection rebalancer: each
tick, an overloaded server asks a bounded number of its oldest connections
to reconnect (clients wait a random jittered delay, then reconnect through
the load balancer), and connections older than a maximum age are recycled.
"""
from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass, field

TICK_SECONDS = 10
CHURN_PER_TICK = 0.0005        # 0.05% of clients leave (and as many join) per tick
NODE_CAPACITY = 10_500         # connections at which a gateway reaches 100% CPU
TOLERANCE = 0.10               # allowed excess over the fleet average
MAX_RECONNECTS_PER_NODE = 200  # per tick: bounds the reconnect wave (no storm)
MAX_JITTER_TICKS = 3           # clients reconnect 1..3 ticks later, at random
MAX_CONNECTION_AGE_TICKS = 720 # 2 hours: even a balanced fleet recycles old sockets
RECONNECT_CLOSE_CODE = 4000    # application close code meaning "please reconnect"


@dataclass
class Node:
    """One gateway server; ``connections`` holds open times, oldest first."""

    name: str
    connections: deque = field(default_factory=deque)

    def count(self) -> int:
        return len(self.connections)


class Fleet:
    """Gateway servers behind a round-robin load balancer, advanced in ticks."""

    def __init__(self, node_count: int, seed: int = 1) -> None:
        if node_count <= 0:
            raise ValueError("need at least one node")
        self.nodes = [Node(f"gw-{index}") for index in range(node_count)]
        self.tick = 0
        self._next_node = 0
        self._rng = random.Random(seed)
        # Clients that were told to reconnect: tick they come back -> how many.
        self._pending: dict[int, int] = {}

    def add_nodes(self, extra: int) -> None:
        """Scale out. Existing connections stay where they are."""
        start = len(self.nodes)
        for index in range(start, start + extra):
            self.nodes.append(Node(f"gw-{index}"))

    def open_connection(self) -> None:
        """Route one new connection: the only moment the balancer decides."""
        node = self.nodes[self._next_node % len(self.nodes)]
        self._next_node += 1
        node.connections.append(self.tick)

    def counts(self) -> list[int]:
        return [node.count() for node in self.nodes]

    def pending_reconnects(self) -> int:
        return sum(self._pending.values())

    def ask_to_reconnect(self, node: Node, how_many: int) -> int:
        """Close the node's oldest connections with the reconnect code."""
        closed = 0
        while closed < how_many and node.connections:
            node.connections.popleft()
            # WHY jitter: if every closed client came back on the same tick
            # they would arrive as one burst and could pile onto one node.
            due = self.tick + self._rng.randint(1, MAX_JITTER_TICKS)
            self._pending[due] = self._pending.get(due, 0) + 1
            closed += 1
        return closed

    def _churn(self) -> None:
        """Normal traffic: a few clients leave every node and as many new ones join."""
        leaving = 0
        for node in self.nodes:
            drop = round(node.count() * CHURN_PER_TICK)
            for _ in range(min(drop, node.count())):
                node.connections.popleft()
            leaving += drop
        for _ in range(leaving):
            self.open_connection()

    def advance(self) -> None:
        """One tick: due reconnects arrive through the balancer, then churn."""
        self.tick += 1
        for _ in range(self._pending.pop(self.tick, 0)):
            self.open_connection()
        self._churn()


# --- original version ----------------------------------------------------
def naive_tick(fleet: Fleet) -> int:
    """The bug: nothing ever moves an existing connection. Returns reconnects asked."""
    return 0


# --- fixed version -------------------------------------------------------
def overload_threshold(fleet: Fleet, tolerance: float = TOLERANCE) -> float:
    """Connection count above which a node sheds; based on the fleet average."""
    total = sum(fleet.counts()) + fleet.pending_reconnects()
    return total / len(fleet.nodes) * (1 + tolerance)


def expired_connections(node: Node, now: int, max_age: int) -> int:
    """How many of the node's connections are older than ``max_age`` ticks."""
    expired = 0
    for opened_at in node.connections:
        if now - opened_at < max_age:
            break   # connections are oldest first, so the rest are younger
        expired += 1
    return expired


def rebalance_tick(fleet: Fleet, max_per_node: int = MAX_RECONNECTS_PER_NODE,
                   max_age: int = MAX_CONNECTION_AGE_TICKS) -> int:
    """Ask overloaded or too-old connections to reconnect, bounded per node."""
    if max_per_node < 0 or max_age <= 0:
        raise ValueError("max_per_node must be >= 0 and max_age > 0")
    threshold = overload_threshold(fleet)
    asked = 0
    for node in fleet.nodes:
        # Pending clients count toward the average (they will come back),
        # so a node is only "overloaded" relative to the real fleet size.
        excess = max(0, int(node.count() - threshold))
        too_old = expired_connections(node, fleet.tick, max_age)
        # WHY the cap: closing thousands of sockets at once is a reconnect
        # storm (TLS handshakes, auth, resubscribe) that can itself overload.
        asked += fleet.ask_to_reconnect(node, min(max(excess, too_old), max_per_node))
    return asked


# --- simulation ----------------------------------------------------------
@dataclass
class RunResult:
    max_counts: list[int]          # most-loaded node's connections after each tick
    reconnects: list[int]          # reconnects asked in each tick
    final_counts: list[int]


def simulate_scale_out(use_rebalancer: bool, ticks: int, old_nodes: int = 4,
                       new_nodes: int = 4, per_node: int = 10_000,
                       seed: int = 1) -> RunResult:
    """Fill ``old_nodes`` with ``per_node`` connections, scale out, run ``ticks``."""
    if ticks < 0 or per_node < 0 or new_nodes < 0:
        raise ValueError("ticks, per_node and new_nodes must be >= 0")
    fleet = Fleet(old_nodes, seed)
    for _ in range(old_nodes * per_node):
        fleet.open_connection()
    fleet.add_nodes(new_nodes)
    result = RunResult([], [], [])
    for _ in range(ticks):
        asked = rebalance_tick(fleet) if use_rebalancer else naive_tick(fleet)
        fleet.advance()
        result.reconnects.append(asked)
        result.max_counts.append(max(fleet.counts()))
    result.final_counts = fleet.counts()
    return result


def cpu_percent(connections: int) -> float:
    """CPU use of a gateway, which scales with its open connections."""
    return 100.0 * connections / NODE_CAPACITY


def ticks_to_balance(result: RunResult, total_nodes: int, total_connections: int,
                     tolerance: float = TOLERANCE) -> int:
    """First tick (1-based) from which no node ever exceeds average * (1 + tolerance).

    Returns -1 if the fleet is still unbalanced at the end of the run.
    """
    limit = total_connections / total_nodes * (1 + tolerance)
    balanced_since = -1
    for index, busiest in enumerate(result.max_counts):
        if busiest > limit:
            balanced_since = -1
        elif balanced_since == -1:
            balanced_since = index + 1
    return balanced_since
