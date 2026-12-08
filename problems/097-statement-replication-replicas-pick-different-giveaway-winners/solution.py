"""Replicate what a write *did*, not the command that produced it.

A giveaway service replicated its primary database by shipping each write
command to the read replicas, which ran it again ("statement-based"
replication). Two commands were not deterministic: "pick a random winner"
and "expire this code one hour from now". Each replica ran them with its own
random generator and its own (later) clock, so replicas stored different
winners and different expiry times than the primary, and nobody noticed
because every replica reported "applied OK".

The fix is row-based replication: the primary runs the command once, records
the exact row values it wrote, and replicas only copy those values. A
checksum per node detects any divergence that still slips through.
"""
from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass, field
from typing import Callable

GIVEAWAYS = 500
ENTRANTS_PER_GIVEAWAY = 40
CODE_TTL_SECONDS = 3_600
MAX_REPLICATION_LAG_SECONDS = 3      # replicas apply each write 0-3 s later
REPLICA_COUNT = 2

RowValue = str | int
RowChanges = dict[str, RowValue]


@dataclass(frozen=True)
class Statement:
    """A write command as the application sent it to the primary."""
    operation: str            # "pick_winner", "issue_code" or "set_value"
    key: str
    argument: object = None


@dataclass
class Node:
    """One database server: its own clock reading, random generator and rows."""
    name: str
    rng: random.Random
    now_seconds: int = 0
    rows: dict[str, RowValue] = field(default_factory=dict)

    def apply_changes(self, changes: RowChanges) -> None:
        """Store exact row values (what row-based replication ships)."""
        self.rows.update(changes)


def execute_statement(node: Node, statement: Statement) -> RowChanges:
    """Run one command on ``node`` and return the row values it wrote.

    ``pick_winner`` and ``issue_code`` depend on the node's random generator
    and clock, so running them on two nodes can give two different answers.
    """
    if statement.operation == "pick_winner":
        entrants = list(statement.argument)
        changes: RowChanges = {statement.key: node.rng.choice(entrants)}
    elif statement.operation == "issue_code":
        expires_at = node.now_seconds + CODE_TTL_SECONDS
        changes = {statement.key: expires_at}
    elif statement.operation == "set_value":
        changes = {statement.key: statement.argument}
    else:
        raise ValueError(f"unknown operation {statement.operation!r}")
    node.apply_changes(changes)
    return changes


def build_cluster(seed: int) -> tuple[Node, list[Node]]:
    """A primary and replicas; each server seeds its own random generator."""
    primary = Node("primary", random.Random(seed))
    replicas = []
    for index in range(REPLICA_COUNT):
        replicas.append(Node(f"replica-{index + 1}", random.Random(seed + index + 1)))
    return primary, replicas


def build_workload(seed: int) -> list[Statement]:
    """Giveaway draws, promo codes with an expiry, and plain deterministic writes."""
    rng = random.Random(seed)
    statements = []
    for number in range(GIVEAWAYS):
        entrants = [f"user-{rng.randrange(100_000)}" for _ in range(ENTRANTS_PER_GIVEAWAY)]
        statements.append(Statement("pick_winner", f"giveaway:{number}:winner", tuple(entrants)))
        statements.append(Statement("issue_code", f"code:{number}:expires_at"))
        statements.append(Statement("set_value", f"giveaway:{number}:status", "drawn"))
    return statements


def naive_statement_replication(primary: Node, replicas: list[Node],
                                statements: list[Statement], lag_seed: int) -> None:
    """Original: every replica re-runs each command with its own clock and RNG."""
    lag_rng = random.Random(lag_seed)
    for tick, statement in enumerate(statements):
        primary.now_seconds = tick
        execute_statement(primary, statement)
        for replica in replicas:
            # The replica receives the command a little later, so "now" is later.
            replica.now_seconds = tick + lag_rng.randint(0, MAX_REPLICATION_LAG_SECONDS)
            execute_statement(replica, statement)


def row_based_replication(primary: Node, replicas: list[Node],
                          statements: list[Statement], lag_seed: int) -> None:
    """Fix: the primary decides every value once; replicas copy the values."""
    lag_rng = random.Random(lag_seed)
    for tick, statement in enumerate(statements):
        primary.now_seconds = tick
        changes = execute_statement(primary, statement)
        for replica in replicas:
            # Lag still exists, but it no longer changes what gets stored.
            replica.now_seconds = tick + lag_rng.randint(0, MAX_REPLICATION_LAG_SECONDS)
            replica.apply_changes(changes)


def table_checksum(node: Node) -> str:
    """Order-independent fingerprint of all rows, to compare servers cheaply."""
    digest = hashlib.sha256()
    for key in sorted(node.rows):
        digest.update(f"{key}={node.rows[key]!r}\n".encode())
    return digest.hexdigest()


def diverged_keys(primary: Node, replica: Node) -> list[str]:
    """Keys whose value on the replica differs from (or is missing vs.) the primary."""
    different = []
    for key in sorted(set(primary.rows) | set(replica.rows)):
        if primary.rows.get(key) != replica.rows.get(key):
            different.append(key)
    return different


Replicator = Callable[[Node, list[Node], list[Statement], int], None]


def count_divergence(replicate: Replicator, seed: int = 7) -> dict[str, int]:
    """Run the workload with one replication strategy; count wrong rows per replica."""
    primary, replicas = build_cluster(seed)
    replicate(primary, replicas, build_workload(seed), seed)
    counts = {}
    for replica in replicas:
        counts[replica.name] = len(diverged_keys(primary, replica))
    return counts
