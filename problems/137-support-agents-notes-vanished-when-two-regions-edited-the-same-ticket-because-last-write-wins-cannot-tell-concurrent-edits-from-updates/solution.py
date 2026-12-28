"""Keep both versions when two regions edit the same record at the same time.

The helpdesk stored tickets in a multi-region database that resolved
conflicting replicas by last-write-wins (LWW): the write with the later
timestamp survives. When agents in two regions edited the same ticket before
replication caught up, the later edit silently replaced the other, and an
agent's notes vanished. LWW cannot tell "B saw A's edit and replaced it" from
"A and B edited independently"; both look like two timestamps.

The fix tags every version with a version vector (one counter per replica).
If one vector includes the other, the newer version replaces the older. If
neither includes the other, the edits were concurrent, so both are kept as
siblings and returned to the application, which merges them on its next write.
"""
from __future__ import annotations

from dataclasses import dataclass

VersionVector = dict[str, int]


def descends(newer: VersionVector, older: VersionVector) -> bool:
    """True if ``newer`` has seen everything ``older`` has (counter by counter)."""
    for replica, count in older.items():
        if newer.get(replica, 0) < count:
            return False
    return True


def merge_vectors(vectors: list[VersionVector]) -> VersionVector:
    """The smallest vector that descends from all of the given ones."""
    merged: VersionVector = {}
    for vector in vectors:
        for replica, count in vector.items():
            merged[replica] = max(merged.get(replica, 0), count)
    return merged


@dataclass(frozen=True)
class Version:
    value: str
    vector: tuple[tuple[str, int], ...]   # hashable form of a VersionVector

    def as_dict(self) -> VersionVector:
        return dict(self.vector)


def make_version(value: str, vector: VersionVector) -> Version:
    return Version(value, tuple(sorted(vector.items())))


def keep_latest(versions: list[Version]) -> list[Version]:
    """Drop every version that another (different) version descends from."""
    survivors = []
    for candidate in versions:
        superseded = False
        for other in versions:
            if other != candidate and descends(other.as_dict(), candidate.as_dict()):
                superseded = True
                break
        if not superseded and candidate not in survivors:
            survivors.append(candidate)
    return survivors


class Replica:
    """One region's copy of a single ticket's notes."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.versions: list[Version] = []

    def read(self) -> tuple[list[str], VersionVector]:
        """All current values (siblings) and the context to pass back on write."""
        values = [version.value for version in self.versions]
        context = merge_vectors([version.as_dict() for version in self.versions])
        return values, context

    def write(self, value: str, context: VersionVector) -> None:
        """Store a value that replaces everything the writer had read (its context)."""
        vector = dict(context)
        # Our counter must exceed every value of it seen anywhere, so the new
        # version can never be mistaken for an older write of this replica.
        known = merge_vectors([context] + [version.as_dict() for version in self.versions])
        vector[self.name] = known.get(self.name, 0) + 1
        self.versions = keep_latest(self.versions + [make_version(value, vector)])

    def receive(self, versions: list[Version]) -> None:
        """Replication: combine the other replica's versions with ours."""
        self.versions = keep_latest(self.versions + versions)


def sync(first: Replica, second: Replica) -> None:
    """Exchange versions in both directions, as background replication does."""
    first_versions = list(first.versions)
    first.receive(second.versions)
    second.receive(first_versions)


def naive_lww_merge(first: tuple[float, str], second: tuple[float, str]) -> tuple[float, str]:
    """Original conflict rule: the (timestamp, value) with the later timestamp wins."""
    if second[0] > first[0]:
        return second
    return first
