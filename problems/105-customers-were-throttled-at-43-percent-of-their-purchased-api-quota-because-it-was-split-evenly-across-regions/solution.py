"""Share one customer's global API quota across regions by demand, not evenly.

A customer bought 1,000 requests/second. Each of 5 regions enforced its own
limiter, and the global limit was split statically: 200 req/s per region. The
customer's traffic came mostly from one or two regions, so those regions
throttled while the others sat almost unused, and the customer was capped far
below what they paid for.

The fix is a coordinator that every few seconds collects each region's
*attempted* request count (served + rejected) and reallocates the quota in
proportion to that demand. Every region keeps a small floor so new traffic can
start anywhere, and the shares never add up to more than the global limit.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

GLOBAL_LIMIT_PER_SECOND = 1_000           # what the customer pays for
REGIONS = ["us-east", "eu-west", "ap-south", "sa-east", "af-south"]
MIN_SHARE_PER_REGION = 20                 # floor so a quiet region can still start serving
REBALANCE_INTERVAL_SECONDS = 10           # how often regions report to the coordinator

# Given a second, returns the requests each region receives in that second.
DemandFunction = Callable[[int], dict[str, int]]


def static_allocation(regions: list[str], global_limit: int) -> dict[str, int]:
    """Original design: every region gets the same fixed slice of the limit."""
    share = global_limit // len(regions)
    return {region: share for region in regions}


def demand_weighted_allocation(demand: dict[str, int], global_limit: int,
                               floor: int = MIN_SHARE_PER_REGION) -> dict[str, int]:
    """Split the limit by reported demand, with a floor per region.

    The result never sums to more than global_limit, so even if every region
    uses its whole share at once the customer cannot exceed what they bought.
    """
    if floor * len(demand) > global_limit:
        raise ValueError("floors alone would exceed the global limit")
    allocation = {region: floor for region in demand}
    remaining = global_limit - floor * len(demand)
    # Only demand above the floor competes for the rest of the limit.
    extra_demand = {region: max(0, wanted - floor) for region, wanted in demand.items()}
    total_extra = sum(extra_demand.values())
    if total_extra == 0:
        # Nobody needs more than the floor: spread the rest evenly as headroom.
        return spread_evenly(allocation, remaining)
    for region, wanted in extra_demand.items():
        # Integer division rounds down, so the sum stays within the limit.
        allocation[region] += remaining * wanted // total_extra
    return allocation


def spread_evenly(allocation: dict[str, int], amount: int) -> dict[str, int]:
    """Add an equal integer part of `amount` to every region."""
    per_region = amount // len(allocation)
    return {region: share + per_region for region, share in allocation.items()}


@dataclass
class RegionLimiter:
    """One region's limiter: a per-second window of `quota` requests."""
    quota: int
    attempted_since_report: int = 0

    def handle_second(self, requests: int) -> int:
        """Serve up to the quota this second; return how many were served."""
        # Count every attempt, including rejected ones: reporting only served
        # requests would hide the unmet demand from the coordinator.
        self.attempted_since_report += requests
        return min(requests, self.quota)

    def take_report(self) -> int:
        """Hand the attempted count to the coordinator and start a new interval."""
        attempted = self.attempted_since_report
        self.attempted_since_report = 0
        return attempted


@dataclass
class SimulationResult:
    """Totals over the whole run."""
    requested: int = 0
    served: int = 0
    max_quota_sum: int = 0
    max_served_in_one_second: int = 0

    def served_fraction(self) -> float:
        """Share of requests that were not throttled."""
        return self.served / self.requested if self.requested else 1.0


def simulate(demand_at: DemandFunction, seconds: int, rebalance: bool,
             report_attempted: bool = True) -> SimulationResult:
    """Run every region second by second on a fake clock.

    demand_at(second) returns requests per region for that second. With
    rebalance=False the static split is kept for the whole run.
    """
    limiters = {region: RegionLimiter(quota)
                for region, quota in static_allocation(REGIONS, GLOBAL_LIMIT_PER_SECOND).items()}
    served_in_interval = {region: 0 for region in REGIONS}
    result = SimulationResult()
    for second in range(seconds):
        if rebalance and second > 0 and second % REBALANCE_INTERVAL_SECONDS == 0:
            rebalance_limiters(limiters, served_in_interval, report_attempted)
        result.max_quota_sum = max(result.max_quota_sum,
                                   sum(limiter.quota for limiter in limiters.values()))
        served_this_second = 0
        for region, requests in demand_at(second).items():
            served = limiters[region].handle_second(requests)
            served_in_interval[region] += served
            result.requested += requests
            served_this_second += served
        result.served += served_this_second
        result.max_served_in_one_second = max(result.max_served_in_one_second, served_this_second)
    return result


def rebalance_limiters(limiters: dict[str, RegionLimiter], served_in_interval: dict[str, int],
                       report_attempted: bool) -> None:
    """Coordinator step: collect per-region rates and push new quotas."""
    demand_per_second = {}
    for region, limiter in limiters.items():
        attempted = limiter.take_report()
        # report_attempted=False models the buggy variant that reports served traffic.
        reported = attempted if report_attempted else served_in_interval[region]
        demand_per_second[region] = reported // REBALANCE_INTERVAL_SECONDS
        served_in_interval[region] = 0
    new_quotas = demand_weighted_allocation(demand_per_second, GLOBAL_LIMIT_PER_SECOND)
    for region, quota in new_quotas.items():
        limiters[region].quota = quota


def concentrated_demand(second: int) -> dict[str, int]:
    """The incident's traffic: 980 req/s, almost all from two regions."""
    return {"us-east": 700, "eu-west": 250, "ap-south": 10, "sa-east": 10, "af-south": 10}


def follow_the_sun_demand(second: int) -> dict[str, int]:
    """Same total, but after 60 s the busy region moves from us-east to ap-south."""
    if second < 60:
        return concentrated_demand(second)
    return {"us-east": 10, "eu-west": 250, "ap-south": 700, "sa-east": 10, "af-south": 10}
