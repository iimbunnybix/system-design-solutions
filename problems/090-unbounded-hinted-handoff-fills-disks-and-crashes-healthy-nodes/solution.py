"""Hinted handoff with no limits fills the disks of the healthy nodes.

A Dynamo-style key-value store keeps each key on 3 of 5 nodes. When one
replica is down, the coordinator stores a "hint" (a copy of the write) and
replays it when the replica returns. The original code kept hints forever and
without any size limit, so during a long outage the surviving nodes' disks
filled with hints until they crashed too, and writes started failing.

The fix bounds hints in time (only while the target has been down for less
than ``max_hint_window``) and in space (a per-node hint budget). Once a hint
cannot be stored, the target is marked as needing anti-entropy repair, which
copies the missed data back after the outage, instead of risking the
healthy nodes.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

NODE_COUNT = 5
REPLICATION_FACTOR = 3
WRITE_QUORUM = 2
MIB = 1024 * 1024
GIB = 1024 * MIB
# Cassandra's max_hint_window defaults to 3 hours; ours is shorter on purpose.
DEFAULT_MAX_HINT_WINDOW_MINUTES = 60
DEFAULT_HINT_BUDGET_BYTES = 1 * GIB


@dataclass(frozen=True)
class Hint:
    target: int
    key: str


@dataclass
class Node:
    node_id: int
    free_disk_bytes: int
    up: bool = True
    down_since_minute: int | None = None
    keys: set[str] = field(default_factory=set)
    hints: list[Hint] = field(default_factory=list)
    hint_bytes: int = 0


@dataclass
class HintPolicy:
    """Limits on hints. The original code had none (both set to None)."""

    max_hint_window_minutes: int | None
    hint_budget_bytes: int | None


NAIVE_POLICY = HintPolicy(max_hint_window_minutes=None, hint_budget_bytes=None)
BOUNDED_POLICY = HintPolicy(DEFAULT_MAX_HINT_WINDOW_MINUTES, DEFAULT_HINT_BUDGET_BYTES)


def replicas_for(key: str, node_count: int = NODE_COUNT) -> list[int]:
    """The key's preference list: the node its hash picks plus the next ones."""
    digest = hashlib.blake2b(key.encode("utf-8"), digest_size=8).digest()
    first = int.from_bytes(digest, "big") % node_count
    return [(first + offset) % node_count for offset in range(REPLICATION_FACTOR)]


@dataclass
class Cluster:
    nodes: list[Node]
    policy: HintPolicy
    value_bytes: int
    failed_writes: int = 0
    hints_dropped: int = 0
    needs_repair: set[int] = field(default_factory=set)
    crashed_by_hints: list[tuple[int, int]] = field(default_factory=list)

    def take_down(self, node_id: int, minute: int) -> None:
        """Mark a node as down (an outage, or a crash caused by a full disk)."""
        node = self.nodes[node_id]
        node.up = False
        node.down_since_minute = minute

    def write(self, key: str, minute: int) -> bool:
        """Write to every live replica, hint the dead ones; True if quorum acked."""
        replicas = replicas_for(key, len(self.nodes))
        live = [node_id for node_id in replicas if self.nodes[node_id].up]
        # A hint is not a replica: it does not count towards the quorum.
        if len(live) < WRITE_QUORUM:
            self.failed_writes += 1
            return False
        for node_id in live:
            self.nodes[node_id].keys.add(key)
        coordinator = self.nodes[live[0]]
        for node_id in replicas:
            if not self.nodes[node_id].up:
                self._store_hint(coordinator, node_id, key, minute)
        return True

    def _store_hint(self, coordinator: Node, target: int, key: str, minute: int) -> None:
        """Keep a hint if the policy allows it; otherwise schedule a repair."""
        if not coordinator.up:
            # The coordinator just crashed on an earlier hint of this write.
            return
        if not self._hint_allowed(coordinator, target, minute):
            self.hints_dropped += 1
            # The target will miss this write; only repair can bring it back.
            self.needs_repair.add(target)
            return
        coordinator.hints.append(Hint(target, key))
        coordinator.hint_bytes += self.value_bytes
        if coordinator.hint_bytes > coordinator.free_disk_bytes:
            # The disk is full: the node can no longer write anything.
            self.crashed_by_hints.append((coordinator.node_id, minute))
            self.take_down(coordinator.node_id, minute)

    def _hint_allowed(self, coordinator: Node, target: int, minute: int) -> bool:
        """Check the time window and the space budget of the policy."""
        window = self.policy.max_hint_window_minutes
        down_since = self.nodes[target].down_since_minute
        if window is not None and down_since is not None and minute - down_since >= window:
            return False
        budget = self.policy.hint_budget_bytes
        if budget is not None and coordinator.hint_bytes + self.value_bytes > budget:
            return False
        return True

    def recover(self, node_id: int) -> int:
        """Bring a node back and replay the hints held for it; return how many."""
        node = self.nodes[node_id]
        node.up = True
        node.down_since_minute = None
        replayed = 0
        for holder in self.nodes:
            if not holder.up:
                continue
            kept = []
            for hint in holder.hints:
                if hint.target == node_id:
                    node.keys.add(hint.key)
                    replayed += 1
                else:
                    kept.append(hint)
            holder.hint_bytes -= (len(holder.hints) - len(kept)) * self.value_bytes
            holder.hints = kept
        return replayed


def new_cluster(policy: HintPolicy, free_disk_bytes: int, value_bytes: int) -> Cluster:
    """A healthy 5-node cluster with the same free disk on every node."""
    nodes = [Node(node_id, free_disk_bytes) for node_id in range(NODE_COUNT)]
    return Cluster(nodes, policy, value_bytes)


def run_outage(policy: HintPolicy, outage_minutes: int, writes_per_minute: int,
               free_disk_bytes: int, value_bytes: int, dead_node: int = 0) -> Cluster:
    """One node is down for ``outage_minutes`` while writes keep coming."""
    cluster = new_cluster(policy, free_disk_bytes, value_bytes)
    cluster.take_down(dead_node, minute=0)
    for minute in range(outage_minutes):
        for number in range(writes_per_minute):
            cluster.write(f"doc-{minute}-{number}", minute)
    return cluster


def keys_missing_on(cluster: Cluster, node_id: int) -> int:
    """How many keys this node should hold (by preference list) but does not."""
    expected = set()
    for node in cluster.nodes:
        for key in node.keys:
            if node_id in replicas_for(key, len(cluster.nodes)):
                expected.add(key)
    return len(expected - cluster.nodes[node_id].keys)


def repair(cluster: Cluster, node_id: int) -> int:
    """Anti-entropy repair: copy every key the node should hold from its peers.

    A stand-in for Merkle-tree repair (problem 015). It is slower and heavier
    than replaying hints, which is why hints are still used for short outages.
    """
    copied = 0
    target = cluster.nodes[node_id]
    for peer in cluster.nodes:
        if peer.node_id == node_id or not peer.up:
            continue
        for key in peer.keys:
            if key not in target.keys and node_id in replicas_for(key, len(cluster.nodes)):
                target.keys.add(key)
                copied += 1
    cluster.needs_repair.discard(node_id)
    return copied
