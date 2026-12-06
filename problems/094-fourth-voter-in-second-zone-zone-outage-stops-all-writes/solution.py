"""Place consensus voters so that losing one zone never stops writes.

A coordination cluster (etcd/ZooKeeper/Raft) accepts a write only when a
majority of ALL voters acknowledge it. The team ran 3 voters in two zones
(2 + 1), then "added redundancy" with a 4th voter in the smaller zone (2 + 2).
A majority of 4 is 3, so losing either zone now leaves 2 voters and stops all
writes, and 4 voters still survive only one node failure, like 3 did.

This module checks a layout before it is applied: it reports how many node
failures it tolerates, which zone outages it survives, and plans a layout
with an odd number of voters spread over at least three zones (a small
vote-only "witness" can be the third).
"""
from __future__ import annotations

from math import comb

Layout = dict[str, int]   # zone name -> number of voters in that zone

ORIGINAL_LAYOUT: Layout = {"zone-a": 2, "zone-b": 1}
NODE_FAILURE_PROBABILITY = 0.01   # chance a given voter is down at a given moment
MIN_ZONES_FOR_ZONE_TOLERANCE = 3


def majority(voter_count: int) -> int:
    """Votes needed to commit: more than half of all voters, alive or not."""
    return voter_count // 2 + 1


def total_voters(layout: Layout) -> int:
    """Number of voters across all zones."""
    return sum(layout.values())


def node_failures_tolerated(layout: Layout) -> int:
    """How many voters can fail (anywhere) while a majority is still alive."""
    voters = total_voters(layout)
    return voters - majority(voters)


def survives_zone_outage(layout: Layout, lost_zone: str) -> bool:
    """True if the voters outside `lost_zone` still form a majority."""
    remaining = total_voters(layout) - layout[lost_zone]
    return remaining >= majority(total_voters(layout))


def zones_whose_loss_stops_writes(layout: Layout) -> list[str]:
    """Zones that, if they go down, take the cluster's write path with them."""
    fatal_zones = []
    for zone in sorted(layout):
        if not survives_zone_outage(layout, zone):
            fatal_zones.append(zone)
    return fatal_zones


def naive_add_voter(layout: Layout, zone: str) -> Layout:
    """The original change: add one more voter to an existing zone."""
    grown = dict(layout)
    grown[zone] = grown.get(zone, 0) + 1
    return grown


def chance_writes_stop(voter_count: int,
                       failure_probability: float = NODE_FAILURE_PROBABILITY) -> float:
    """Probability that too many voters are down at once (independent failures)."""
    # Writes stop when at least (voters - majority + 1) voters are down.
    first_fatal_count = node_failures_tolerated({"any": voter_count}) + 1
    probability = 0.0
    for down in range(first_fatal_count, voter_count + 1):
        ways = comb(voter_count, down)
        probability += ways * failure_probability ** down * (1 - failure_probability) ** (voter_count - down)
    return probability


def layout_problems(layout: Layout) -> list[str]:
    """Human-readable reasons this layout is unsafe; empty means it is fine."""
    problems = []
    voters = total_voters(layout)
    if voters % 2 == 0:
        problems.append(f"{voters} voters tolerate {node_failures_tolerated(layout)} "
                        f"failure(s), the same as {voters - 1}; the extra voter only "
                        f"adds a failure point")
    for zone in zones_whose_loss_stops_writes(layout):
        problems.append(f"losing {zone} leaves fewer than {majority(voters)} voters")
    return problems


def plan_layout(voter_count: int, zones: list[str]) -> Layout:
    """Spread an odd number of voters so no single zone holds a majority's worth.

    Raises ValueError for layouts that cannot survive a zone outage, rather
    than silently returning one that looks redundant but is not.
    """
    if voter_count % 2 == 0:
        raise ValueError("use an odd number of voters; an even one adds no tolerance")
    if len(zones) < MIN_ZONES_FOR_ZONE_TOLERANCE:
        raise ValueError("need at least 3 zones (a witness can be the third)")
    layout: Layout = {zone: 0 for zone in zones}
    # Round-robin keeps zone sizes within one of each other.
    for index in range(voter_count):
        layout[zones[index % len(zones)]] += 1
    if zones_whose_loss_stops_writes(layout):
        raise ValueError(f"{voter_count} voters cannot survive a zone loss in {zones}")
    return layout
