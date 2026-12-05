"""Give every backend the same number of client connections when clients use subsets.

A fleet of API servers each keeps persistent connections to only a subset of
the storage backends (connecting to all of them would mean tens of thousands
of mostly idle connections). The original code picked each subset at random.
Random choices are uneven: some backends end up in far more subsets than
others, so they carry more connections and more traffic while others idle.

The fix is deterministic subsetting (described in Google's SRE book): clients
are grouped into "rounds"; every round shuffles the backend list with the
same seed and splits it into disjoint subsets, so within a round each backend
is used by exactly one client. Load is then even by construction.
"""
from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass


def naive_random_subset(backends: list[str], client_id: int, subset_size: int,
                        seed: int = 0) -> list[str]:
    """Original code: each client independently picks a random subset."""
    rng = random.Random(f"{seed}:{client_id}")
    return rng.sample(backends, subset_size)


def deterministic_subset(backends: list[str], client_id: int,
                         subset_size: int) -> list[str]:
    """The fix: the client's slice of a shuffle shared by its whole round.

    With B backends and subset size S there are B // S disjoint subsets per
    round. Clients 0..(B//S - 1) form round 0, the next B//S clients round 1,
    and so on. Each round uses a different shuffle so leftover backends (when
    B is not a multiple of S) and neighbouring pairs change from round to round.
    """
    _validate(backends, subset_size)
    subsets_per_round = len(backends) // subset_size
    round_number = client_id // subsets_per_round
    # Every client in the round shuffles with the same seed, so they all see
    # the same order and their slices never overlap.
    shuffled = sorted(backends)
    random.Random(round_number).shuffle(shuffled)
    subset_index = client_id % subsets_per_round
    start = subset_index * subset_size
    return shuffled[start:start + subset_size]


def _validate(backends: list[str], subset_size: int) -> None:
    """Reject subset sizes that cannot be served from this backend list."""
    if subset_size < 1:
        raise ValueError("subset_size must be at least 1")
    if subset_size > len(backends):
        raise ValueError("subset_size cannot exceed the number of backends")


@dataclass(frozen=True)
class LoadReport:
    """How many client connections each backend receives."""
    connections: dict[str, int]

    def busiest(self) -> int:
        """Connections on the most loaded backend."""
        return max(self.connections.values())

    def quietest(self) -> int:
        """Connections on the least loaded backend (0 if one is unused)."""
        return min(self.connections.values())

    def average(self) -> float:
        """Mean connections per backend."""
        return sum(self.connections.values()) / len(self.connections)

    def peak_to_average(self) -> float:
        """How much harder the busiest backend works than the average one.

        Capacity is planned on the average, so this is the overload factor.
        """
        return self.busiest() / self.average()


def connection_counts(backends: list[str], client_count: int, subset_size: int,
                      deterministic: bool) -> LoadReport:
    """Build every client's subset and count connections per backend."""
    counts: Counter[str] = Counter({backend: 0 for backend in backends})
    for client_id in range(client_count):
        if deterministic:
            subset = deterministic_subset(backends, client_id, subset_size)
        else:
            subset = naive_random_subset(backends, client_id, subset_size)
        counts.update(subset)
    return LoadReport(dict(counts))


def make_backends(count: int) -> list[str]:
    """Backend names like storage-007."""
    return [f"storage-{number:03d}" for number in range(count)]
