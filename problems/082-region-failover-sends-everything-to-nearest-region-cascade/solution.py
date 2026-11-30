"""Fail a region over without overloading (and then losing) its neighbour.

When a region went down, global DNS sent all of its traffic to the nearest
healthy region. That region was sized for its own load plus some headroom, not
for two regions' traffic, so it overloaded and failed its health checks, its
traffic moved on to the next region, and that one failed too: a cascading
global outage. This module plans a failover that fills the nearest regions
only up to a safe utilisation, spills the rest to farther regions, and
deliberately sheds what nobody can take, instead of overloading anyone.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

TARGET_UTILISATION = 0.85     # never plan a region above 85% of its capacity
OVERLOAD_UTILISATION = 1.0    # above this a region stops answering health checks


@dataclass
class Region:
    """One serving region and the traffic it currently handles (requests/s)."""

    name: str
    capacity_rps: float
    load_rps: float
    healthy: bool = True

    def spare_rps(self, target: float) -> float:
        """Extra traffic this region can take while staying at or below ``target``."""
        return max(0.0, self.capacity_rps * target - self.load_rps)


@dataclass
class FailoverPlan:
    """How much of the failed region's traffic each region takes, and what is shed."""

    moved_rps: dict[str, float] = field(default_factory=dict)
    shed_rps: float = 0.0


# Latency between regions in ms; lower means "nearer". Symmetric.
Distances = dict[tuple[str, str], float]
Planner = Callable[[list["Region"], "Region", Distances], "FailoverPlan"]


def distance(distances: Distances, first: str, second: str) -> float:
    """Look up the distance in either direction."""
    if (first, second) in distances:
        return distances[(first, second)]
    return distances[(second, first)]


def healthy_by_distance(regions: list[Region], failed: Region,
                        distances: Distances) -> list[Region]:
    """Healthy regions other than ``failed``, nearest first (name breaks ties)."""
    candidates = [region for region in regions if region.healthy and region is not failed]
    candidates.sort(key=lambda region: (distance(distances, failed.name, region.name), region.name))
    return candidates


# --- original version ----------------------------------------------------
def naive_plan(regions: list[Region], failed: Region, distances: Distances) -> FailoverPlan:
    """The bug: all traffic goes to the nearest healthy region, whatever its capacity."""
    plan = FailoverPlan()
    candidates = healthy_by_distance(regions, failed, distances)
    if candidates:
        plan.moved_rps[candidates[0].name] = failed.load_rps
    else:
        plan.shed_rps = failed.load_rps
    return plan


# --- fixed version -------------------------------------------------------
def capacity_aware_plan(regions: list[Region], failed: Region, distances: Distances,
                        target: float = TARGET_UTILISATION) -> FailoverPlan:
    """Fill nearest regions up to ``target`` utilisation, then the next; shed the rest."""
    if not 0.0 < target <= OVERLOAD_UTILISATION:
        raise ValueError("target must be in (0, 1]")
    plan = FailoverPlan()
    remaining = failed.load_rps
    for region in healthy_by_distance(regions, failed, distances):
        if remaining <= 0:
            break
        take = min(remaining, region.spare_rps(target))
        if take > 0:
            plan.moved_rps[region.name] = take
            remaining -= take
    # WHY: rejecting some requests quickly (HTTP 503, lowest priority first)
    # is far better than overloading a region and losing all of its traffic.
    plan.shed_rps = max(0.0, remaining)
    return plan


# --- simulation ----------------------------------------------------------
def apply_plan(regions: list[Region], failed: Region, plan: FailoverPlan) -> None:
    """Move traffic as planned and mark overloaded regions as failed."""
    failed.healthy = False
    failed.load_rps = 0.0
    for region in regions:
        region.load_rps += plan.moved_rps.get(region.name, 0.0)
    for region in regions:
        if region.healthy and region.load_rps > region.capacity_rps * OVERLOAD_UTILISATION:
            region.healthy = False


def simulate_outage(regions: list[Region], first_failure: str, distances: Distances,
                    planner: Planner) -> list[str]:
    """Fail one region, keep failing over until stable; return regions lost, in order."""
    lost = []
    to_fail = [region for region in regions if region.name == first_failure]
    while to_fail:
        failed = to_fail.pop(0)
        plan = planner(regions, failed, distances)
        apply_plan(regions, failed, plan)
        lost.append(failed.name)
        for region in regions:
            if not region.healthy and region.name not in lost and region not in to_fail:
                to_fail.append(region)
    return lost
