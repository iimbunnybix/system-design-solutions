"""Confirm a write after two of three copies are saved, and finish the third later.

A document store keeps three copies of each document. Its coordinator waited
for all three before it confirmed a save, so every save was as slow as the
slowest server, and one broken server made all saves fail. Here the
coordinator confirms after a majority (two) has saved the document. The third
copy still arrives in the background, and copies that fail are written down
for repair instead of being forgotten.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Protocol

REPLICA_COUNT = 3
WRITE_QUORUM = 2  # a majority of 3
WRITE_TIMEOUT_MS = 1_000.0

NORMAL_SAVE_MS = 5.0
# Occasionally any healthy server pauses, for example for a disk flush.
PAUSE_PROBABILITY = 0.01
PAUSE_MS = 200.0


class Replica(Protocol):
    name: str

    def save_duration_ms(self) -> float | None:
        """Time this save takes, or None if the server does not answer."""


@dataclass
class SimulatedReplica:
    """A server with random save times; `slowdown` models a failing disk."""
    name: str
    rng: random.Random
    slowdown: float = 1.0
    is_down: bool = False

    def save_duration_ms(self) -> float | None:
        if self.is_down:
            return None
        duration = NORMAL_SAVE_MS * self.rng.uniform(0.8, 1.2)
        if self.rng.random() < PAUSE_PROBABILITY:
            duration += PAUSE_MS
        return duration * self.slowdown


@dataclass(frozen=True)
class WriteResult:
    confirmed: bool
    latency_ms: float  # how long the caller waited


@dataclass(frozen=True)
class SaveAnswer:
    replica_name: str
    duration_ms: float


def collect_answers(replicas: list[Replica]) -> list[SaveAnswer]:
    """Send the write to every replica; return the answers within the timeout, fastest first.

    The sends happen at the same time, so waiting for N answers takes as long
    as the N-th fastest answer, not the sum of all durations.
    """
    answers = []
    for replica in replicas:
        duration = replica.save_duration_ms()
        if duration is not None and duration <= WRITE_TIMEOUT_MS:
            answers.append(SaveAnswer(replica.name, duration))
    answers.sort(key=lambda answer: answer.duration_ms)
    return answers


def wait_for(answers: list[SaveAnswer], needed: int) -> WriteResult:
    """The caller's view: confirmed at the `needed`-th answer, or failed at the timeout."""
    if len(answers) < needed:
        return WriteResult(False, WRITE_TIMEOUT_MS)
    return WriteResult(True, answers[needed - 1].duration_ms)


def naive_write(replicas: list[Replica]) -> WriteResult:
    """Original coordinator: confirm only when every copy is saved."""
    return wait_for(collect_answers(replicas), needed=len(replicas))


@dataclass
class QuorumCoordinator:
    """Confirms after a quorum and keeps track of copies that are missing."""
    replicas: list[Replica]
    write_quorum: int = WRITE_QUORUM
    # Document ids that each replica still needs; a background job copies them.
    needs_repair: dict[str, set[str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # Two majorities always share a replica, so a majority read sees the newest write.
        if not len(self.replicas) / 2 < self.write_quorum <= len(self.replicas):
            raise ValueError("write_quorum must be a majority of the replicas")

    def write(self, document_id: str) -> WriteResult:
        """Send the write to ALL replicas, but make the caller wait only for the quorum."""
        answers = collect_answers(self.replicas)
        self._update_repairs(document_id, answers)
        return wait_for(answers, self.write_quorum)

    def _update_repairs(self, document_id: str, answers: list[SaveAnswer]) -> None:
        """Remember replicas that missed this write; a newer full save clears the entry."""
        saved_names = {answer.replica_name for answer in answers}
        for replica in self.replicas:
            missing_documents = self.needs_repair.setdefault(replica.name, set())
            if replica.name in saved_names:
                missing_documents.discard(document_id)
            else:
                missing_documents.add(document_id)


def percentile(values: list[float], percent: int) -> float:
    """The value that `percent` % of all values do not exceed (nearest-rank method)."""
    ordered = sorted(values)
    # Round up with integers; the rank of the smallest value is 1.
    rank = max(1, (len(ordered) * percent + 99) // 100)
    return ordered[rank - 1]
