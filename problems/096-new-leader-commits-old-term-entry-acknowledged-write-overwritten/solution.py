"""Raft commit rule: a leader may only count replicas for entries of its own term.

A Raft-style leader marked a log entry from an EARLIER term as committed as
soon as it was stored on a majority of replicas, and told the client the write
succeeded. After the next leader change, a server whose log ended in a newer
term won the election and overwrote that entry everywhere: an acknowledged
write was gone. This is the scenario in Figure 8 of the Raft paper.

This module is a small, deterministic simulation of logs and terms (no
networking, no timers). It replays Figure 8 with the naive commit rule and
with the real Raft rule: a leader advances commitIndex only by counting
replicas of entries from its current term; earlier entries then become
committed indirectly, because they sit before a committed entry in the log.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

SERVER_NAMES = ["S1", "S2", "S3", "S4", "S5"]
FIRST_TERM = 1


@dataclass(frozen=True)
class Entry:
    term: int       # the term of the leader that created this entry
    command: str


@dataclass
class Server:
    name: str
    log: list[Entry] = field(default_factory=list)   # log index 1 is log[0]
    current_term: int = 0

    def last_index(self) -> int:
        return len(self.log)

    def last_term(self) -> int:
        """Term of the last entry, 0 for an empty log."""
        return self.log[-1].term if self.log else 0

    def entry_at(self, index: int) -> Entry:
        """Raft numbers log entries from 1."""
        return self.log[index - 1]


def majority(server_count: int) -> int:
    return server_count // 2 + 1


def log_is_at_least_as_up_to_date(candidate: Server, voter: Server) -> bool:
    """Raft's voting rule: a later last term wins; same last term, longer log wins."""
    if candidate.last_term() != voter.last_term():
        return candidate.last_term() > voter.last_term()
    return candidate.last_index() >= voter.last_index()


# A commit rule gets the leader, how far each server's log matches it, and
# the current commit index, and returns the new commit index.
CommitRule = Callable[[Server, dict[str, int], int], int]


def replicas_holding(match_index: dict[str, int], index: int) -> int:
    """How many servers (leader included) store the leader's entry at `index`."""
    count = 0
    for matched_up_to in match_index.values():
        if matched_up_to >= index:
            count += 1
    return count


def naive_commit_index(leader: Server, match_index: dict[str, int], commit_index: int) -> int:
    """BUGGY: commit the highest entry stored on a majority, whatever its term."""
    needed = majority(len(match_index))
    new_commit = commit_index
    for index in range(commit_index + 1, leader.last_index() + 1):
        if replicas_holding(match_index, index) >= needed:
            new_commit = index
    return new_commit


def raft_commit_index(leader: Server, match_index: dict[str, int], commit_index: int) -> int:
    """FIXED: only an entry from the leader's own term can be committed by counting.

    Older entries before it are then committed too (indirectly), because every
    future leader must hold the counted entry, and therefore everything before it.
    """
    needed = majority(len(match_index))
    new_commit = commit_index
    for index in range(commit_index + 1, leader.last_index() + 1):
        from_current_term = leader.entry_at(index).term == leader.current_term
        if from_current_term and replicas_holding(match_index, index) >= needed:
            new_commit = index
    return new_commit


class Cluster:
    """Five servers; the test script decides who is elected and what is delivered."""

    def __init__(self, commit_rule: CommitRule) -> None:
        self.servers = {name: Server(name) for name in SERVER_NAMES}
        self.commit_rule = commit_rule
        self.leader: Server | None = None
        self.match_index: dict[str, int] = {}
        self.commit_index = 0
        self.acknowledged: list[tuple[int, Entry]] = []   # (index, entry) told "OK"

    def elect(self, candidate_name: str, voter_names: list[str], term: int) -> bool:
        """Candidate asks the listed servers for votes; True if it wins a majority."""
        candidate = self.servers[candidate_name]
        candidate.current_term = term
        votes = 1   # a candidate votes for itself
        for voter_name in voter_names:
            voter = self.servers[voter_name]
            # A voter refuses a stale term or a candidate whose log is behind its own.
            if term > voter.current_term and log_is_at_least_as_up_to_date(candidate, voter):
                voter.current_term = term
                votes += 1
        if votes < majority(len(self.servers)):
            return False
        self._become_leader(candidate)
        return True

    def _become_leader(self, leader: Server) -> None:
        """A new leader knows nothing about followers yet: matchIndex starts at 0."""
        self.leader = leader
        self.match_index = {name: 0 for name in self.servers}
        self.match_index[leader.name] = leader.last_index()

    def client_write(self, command: str) -> int:
        """The leader appends a new entry in its own term; returns its index."""
        leader = self._require_leader()
        leader.log.append(Entry(leader.current_term, command))
        self.match_index[leader.name] = leader.last_index()
        return leader.last_index()

    def replicate(self, follower_name: str, up_to_index: int) -> None:
        """Deliver the leader's log up to `up_to_index` (AppendEntries succeeded)."""
        leader = self._require_leader()
        follower = self.servers[follower_name]
        for index in range(1, up_to_index + 1):
            leader_entry = leader.entry_at(index)
            if index <= follower.last_index() and follower.entry_at(index) != leader_entry:
                # Conflict: the leader's log wins, drop this entry and all after it.
                del follower.log[index - 1:]
            if index > follower.last_index():
                follower.log.append(leader_entry)
        follower.current_term = max(follower.current_term, leader.current_term)
        self.match_index[follower_name] = max(self.match_index[follower_name], up_to_index)

    def advance_commit(self) -> None:
        """Apply the commit rule and acknowledge every newly committed entry."""
        leader = self._require_leader()
        new_commit = self.commit_rule(leader, self.match_index, self.commit_index)
        for index in range(self.commit_index + 1, new_commit + 1):
            self.acknowledged.append((index, leader.entry_at(index)))
        self.commit_index = new_commit

    def crash_leader(self) -> None:
        """The leader stops; its log survives on disk. commit_index is kept,
        because a committed entry must stay committed under every later leader."""
        self.leader = None

    def lost_acknowledged_writes(self) -> list[tuple[int, Entry]]:
        """Acknowledged entries that the current leader's log no longer holds."""
        leader = self._require_leader()
        lost = []
        for index, entry in self.acknowledged:
            if index > leader.last_index() or leader.entry_at(index) != entry:
                lost.append((index, entry))
        return lost

    def _require_leader(self) -> Server:
        if self.leader is None:
            raise RuntimeError("no leader: elect one first")
        return self.leader


def figure_8_until_old_entry_on_majority(commit_rule: CommitRule) -> Cluster:
    """Steps (a)-(c) of Raft Figure 8, ending with S1 leader in term 4.

    Entry "x=2" (term 2) ends up on S1, S2, S3, a majority, while S5 holds a
    conflicting "x=3" (term 3) at the same index.
    """
    cluster = Cluster(commit_rule)
    # (a) S1 leads term 2, writes x=2 at index 1 and reaches only S2.
    assert cluster.elect("S1", ["S2", "S3"], term=2)
    cluster.client_write("x=2")
    cluster.replicate("S2", up_to_index=1)
    cluster.advance_commit()
    cluster.crash_leader()
    # (b) S5 leads term 3 with votes from S3 and S4, writes x=3 locally, crashes.
    assert cluster.elect("S5", ["S3", "S4"], term=3)
    cluster.client_write("x=3")
    cluster.crash_leader()
    # (c) S1 comes back, leads term 4, writes x=4, and copies index 1 to S2 and S3.
    assert cluster.elect("S1", ["S2", "S3"], term=4)
    cluster.client_write("x=4")
    cluster.replicate("S2", up_to_index=1)
    cluster.replicate("S3", up_to_index=1)
    cluster.advance_commit()
    return cluster


def figure_8_with_leader_change(commit_rule: CommitRule,
                                own_entry_replicated: bool = False) -> tuple[Cluster, bool]:
    """Step (d): S1 crashes, S5 tries to lead term 5 and copy its log everywhere.

    With `own_entry_replicated`, S1 first got its term-4 entry x=4 onto S2 and
    S3 (step (e) of the paper). Returns the cluster and whether S5 won.
    """
    cluster = figure_8_until_old_entry_on_majority(commit_rule)
    if own_entry_replicated:
        cluster.replicate("S2", up_to_index=2)
        cluster.replicate("S3", up_to_index=2)
        cluster.advance_commit()
    cluster.crash_leader()
    won = cluster.elect("S5", ["S2", "S3", "S4"], term=5)
    if won:
        for follower in ["S1", "S2", "S3", "S4"]:
            cluster.replicate(follower, up_to_index=cluster.servers["S5"].last_index())
    return cluster, won
