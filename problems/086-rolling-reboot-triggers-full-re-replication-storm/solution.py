"""Do not re-copy a whole node's data when it only rebooted for a few minutes.

A storage cluster keeps 3 replicas of every shard. Its recovery logic treated
any node that stopped heart-beating as lost forever: it immediately copied
all of that node's data (2 TB) to other nodes, and when the node came back
four minutes later after a kernel patch, its data was considered stale and
moved back. A rolling patch of 12 nodes moved 48 TB and saturated the network.

``DelayedRecoveryPlanner`` waits a grace period before re-replicating. A node
that returns in time only receives the writes it missed. A node that stays
away is re-replicated after the delay, and the delay is skipped when so many
nodes are down that shards are close to losing their last copy.
"""
from __future__ import annotations

from dataclasses import dataclass

REPLICATION_FACTOR = 3
NODE_DATA_GB = 2_000                    # each node stores 2 TB of replicas
WRITE_RATE_GB_PER_SECOND = 0.02         # 20 MB/s of new writes land on each node
DEFAULT_GRACE_SECONDS = 600.0           # wait 10 minutes before declaring a node lost


@dataclass
class CopyLog:
    """Running total of data moved over the network, and why."""

    full_copies_gb: float = 0.0
    catch_up_gb: float = 0.0

    def total_gb(self) -> float:
        return self.full_copies_gb + self.catch_up_gb


class NaiveRecoveryPlanner:
    """Original logic: a missing node is lost; a returning node is empty."""

    def __init__(self) -> None:
        self.copies = CopyLog()

    def node_down(self, node: str, now: float) -> None:
        """Re-replicate everything the node held, immediately."""
        self.copies.full_copies_gb += NODE_DATA_GB

    def node_up(self, node: str, now: float) -> None:
        """Its shards were moved away, so rebalancing copies a full node back."""
        self.copies.full_copies_gb += NODE_DATA_GB

    def tick(self, now: float) -> None:
        """Nothing is time-based in the original logic."""


class DelayedRecoveryPlanner(NaiveRecoveryPlanner):
    """Waits ``grace_seconds`` before treating a silent node as lost."""

    def __init__(self, grace_seconds: float = DEFAULT_GRACE_SECONDS) -> None:
        super().__init__()
        self.grace_seconds = grace_seconds
        self.down_since: dict[str, float] = {}
        self.re_replicated: set[str] = set()

    def node_down(self, node: str, now: float) -> None:
        """Start the grace timer; copy at once only if replicas are at risk."""
        self.down_since[node] = now
        if self._replicas_at_risk():
            self._re_replicate_all_down_nodes()

    def tick(self, now: float) -> None:
        """Re-replicate nodes that have been away longer than the grace period."""
        for node, since in self.down_since.items():
            if node not in self.re_replicated and now - since >= self.grace_seconds:
                self._re_replicate(node)

    def node_up(self, node: str, now: float) -> None:
        """Catch the node up on missed writes, or rebuild it if it was given up on."""
        # Check the timer first: tick() may not have run since the deadline passed.
        self.tick(now)
        since = self.down_since.pop(node)
        if node in self.re_replicated:
            # Its shards already live elsewhere; it rejoins as an empty node.
            self.re_replicated.discard(node)
            self.copies.full_copies_gb += NODE_DATA_GB
            return
        # Its data on disk is intact, only the writes during the outage are missing.
        self.copies.catch_up_gb += (now - since) * WRITE_RATE_GB_PER_SECOND

    def is_degraded(self) -> bool:
        """True while some down node's shards are still one replica short."""
        for node in self.down_since:
            if node not in self.re_replicated:
                return True
        return False

    def _replicas_at_risk(self) -> bool:
        """With RF-1 nodes down, some shard may be left with a single copy.

        Waiting is only safe while every shard still has at least two live
        replicas; beyond that one more failure could lose data.
        """
        return len(self.down_since) >= REPLICATION_FACTOR - 1

    def _re_replicate_all_down_nodes(self) -> None:
        for node in self.down_since:
            if node not in self.re_replicated:
                self._re_replicate(node)

    def _re_replicate(self, node: str) -> None:
        self.re_replicated.add(node)
        self.copies.full_copies_gb += NODE_DATA_GB


def rolling_reboot(planner: NaiveRecoveryPlanner, nodes: list[str],
                   reboot_seconds: float, gap_seconds: float) -> CopyLog:
    """Reboot nodes one after another, checking timers once per second."""
    now = 0.0
    for node in nodes:
        planner.node_down(node, now)
        tick_until(planner, now, now + reboot_seconds)
        now += reboot_seconds
        planner.node_up(node, now)
        tick_until(planner, now, now + gap_seconds)
        now += gap_seconds
    return planner.copies


def tick_until(planner: NaiveRecoveryPlanner, start: float, end: float) -> None:
    """Advance the fake clock in 1-second steps, calling tick() at each."""
    second = start
    while second < end:
        planner.tick(second)
        second += 1.0
