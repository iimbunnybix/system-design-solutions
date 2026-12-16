"""Place replicas in fixed groups so that a power cut rarely destroys data.

A storage cluster kept three copies of every chunk on three randomly chosen
servers. With thousands of chunks, most possible trios of servers held all
copies of some chunk, so when three servers did not come back after a power
cut, data was nearly always lost. This module allows only a small number of
trios ("copysets"). Three lost servers then destroy data only if they happen
to be one of those few trios.
"""
from __future__ import annotations

import math
import random

REPLICAS = 3

# The set of servers that together hold every copy of a chunk.
CopySet = frozenset[int]


def naive_placement(server_count: int, chunk_count: int, rng: random.Random) -> list[CopySet]:
    """Original: each chunk goes to three servers chosen freely at random."""
    servers = range(server_count)
    placement = []
    for _ in range(chunk_count):
        placement.append(frozenset(rng.sample(servers, REPLICAS)))
    return placement


def split_into_copysets(servers: list[int]) -> list[CopySet]:
    """Cut a list of servers into trios.

    If the count is not a multiple of three, the last trio also takes servers
    from the front of the list, so that no server is left without data.
    """
    copysets = []
    for start in range(0, len(servers), REPLICAS):
        group = servers[start:start + REPLICAS]
        missing = REPLICAS - len(group)
        copysets.append(frozenset(group + servers[:missing]))
    return copysets


def build_copysets(server_count: int, shuffles: int, rng: random.Random) -> list[CopySet]:
    """Create the allowed trios: shuffle all servers and cut the list, `shuffles` times.

    Every shuffle gives each server up to two more partners. More partners
    make it faster to rebuild a dead server, but also add trios that can fail.
    """
    if server_count < REPLICAS:
        raise ValueError(f"need at least {REPLICAS} servers")
    if shuffles < 1:
        raise ValueError("need at least one shuffle")
    copysets: list[CopySet] = []
    for _ in range(shuffles):
        servers = list(range(server_count))
        rng.shuffle(servers)
        copysets.extend(split_into_copysets(servers))
    return copysets


def copyset_placement(copysets: list[CopySet], chunk_count: int,
                      rng: random.Random) -> list[CopySet]:
    """Fixed: each chunk goes to one of the allowed trios."""
    placement = []
    for _ in range(chunk_count):
        placement.append(rng.choice(copysets))
    return placement


def lost_chunks(placement: list[CopySet], dead_servers: set[int]) -> int:
    """How many chunks have all their copies on dead servers."""
    lost = 0
    for holders in placement:
        if holders <= dead_servers:
            lost += 1
    return lost


def chance_of_loss(placement: list[CopySet], server_count: int) -> float:
    """Probability that losing three random servers destroys at least one chunk.

    Exact, not simulated: the share of all possible trios that hold some chunk.
    """
    dangerous_trios = len(set(placement))
    return dangerous_trios / math.comb(server_count, REPLICAS)


def partner_count(placement: list[CopySet], server: int) -> int:
    """How many other servers can help to rebuild this one after it fails."""
    partners: set[int] = set()
    for holders in placement:
        if server in holders:
            partners |= holders
    return len(partners - {server})
