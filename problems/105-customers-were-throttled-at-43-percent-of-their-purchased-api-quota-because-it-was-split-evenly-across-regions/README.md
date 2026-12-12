# 105 · Customers were throttled at 43% of their purchased API quota because it was split evenly across regions

## Problem
A public API sells rate limits per customer: one enterprise customer paid for
**1,000 requests/second**. The API runs in 5 regions, each with its own
in-memory limiter so that a request never waits on a cross-region call. To
keep the global limit, the platform split it statically: **200 req/s per
region**.

The customer's servers were almost all in North America and Europe. Their
traffic was about 980 req/s: 700 from us-east, 250 from eu-west and 10 from
each of the other three regions. us-east and eu-west returned `429 Too Many
Requests` all day while the other regions used a few percent of their slice.
The customer opened a P1 ticket: their dashboards showed they were throttled
at well under half of what they paid for, and they threatened to churn.

In the simulation (120 s, static split), the customer is capped at **430
req/s, 43% of the purchased limit**, and only **43.9%** of their requests are
served.

## Root cause
A global limit was turned into **five independent local limits sized for
evenly spread traffic**. Unused quota in one region cannot be used by another,
so the effective limit is the sum of `min(demand, 200)` over the regions,
which for concentrated traffic is far below 1,000. Real customer traffic is
rarely even: it follows where the customer's servers and users are, and moves
during the day.

## Solution
Keep the fast local limiters, but let a **coordinator** move quota to where
the demand is (`demand_weighted_allocation`, `rebalance_limiters`):

1. Every 10 s each region reports how many requests it **received**,
   including the ones it rejected.
2. The coordinator gives every region a **floor** of 20 req/s, so traffic
   that appears in a quiet region is not rejected outright, and splits the
   rest of the limit in proportion to each region's demand above the floor.
3. Shares are rounded down, so they **never add up to more than 1,000**: even
   if every region uses its whole share at the same moment, the customer
   cannot exceed the limit, and the regions never have to talk to each other
   on the request path.

For the incident traffic the coordinator gives us-east 692, eu-west 247 and
20 to each of the others.

| 120 s simulation | Max served req/s | Requests served |
|---|---|---|
| Static split (incident traffic) | 430 | 43.9% |
| Demand-weighted (incident traffic) | 969 | **94.3%** |
| Demand-weighted, busy region moves us-east → ap-south at 60 s | 969 | 88.6% |
| Same, but regions report **served** instead of received requests | 968 | 57.4% |

The first 10 s of every run still use the static split, and after the move
ap-south is throttled for one interval until the next rebalance; that is
where the remaining 429s come from.

The last row shows a subtle bug to avoid: a throttled region that reports
only what it served looks like it needs exactly its current share, so its
quota can never grow to match the real demand.

## Trade-offs
- **Reaction time.** Quota follows traffic only once per interval; shorter
  intervals react faster but cost more coordinator traffic. Allowing a short
  burst above the share (borrowing) helps, at the cost of a small, bounded
  overshoot of the global limit.
- **Floors cost headroom.** Three quiet regions hold 60 req/s between them,
  which is why the customer gets 969 rather than 980. Smaller floors waste
  less but reject more of the first requests in a newly busy region.
- **Coordinator failure.** If the coordinator is down, regions keep their
  last shares: the global limit still holds, the split just stops adapting.
- **Alternatives:** one central counter (exact, but adds a cross-region round
  trip to every request; see problem 009 for a shared-store limiter), or
  regions syncing counts with each other (gossip), which is more complex and
  can briefly overshoot.

## Run
```bash
python -m unittest -v test_solution.py
```
