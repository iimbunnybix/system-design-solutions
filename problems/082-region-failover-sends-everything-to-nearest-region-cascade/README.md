# 082 · One region went down and took the other two with it within minutes

## Problem
A SaaS product serves from three regions: `us-east`, `us-west` and
`eu-west`, each normally at 50-60% of its capacity. When a power problem took
`us-east` offline, global DNS steered its users to the nearest healthy
region. Four minutes later `us-west` failed its health checks, and its
traffic moved to `eu-west`, which collapsed as well. A one-region incident
became a global outage that lasted until engineers manually blocked part of
the traffic and brought regions back one at a time.

## Root cause
The failover policy (`naive_plan`) was "send the failed region's traffic to
the **nearest** healthy region". Distance was the only input; capacity was
never checked. In the reproduction:
- `us-east` (600 rps) fails and all of it goes to `us-west` (500 of 1,000
  rps in use). `us-west` now has **1,100 rps on 1,000 rps of capacity**,
  overloads and fails;
- its 1,100 rps go to `eu-west` (400 of 800 in use), which reaches 1,500 rps
  and fails.

`simulate_outage` loses `["us-east", "us-west", "eu-west"]`. Each failover
made the next one bigger, a classic cascading failure.

## Solution
`capacity_aware_plan` treats the failed region's load as something to
**distribute**, not something to move:
1. healthy regions are visited nearest first (ties broken by name, so plans
   are deterministic);
2. each takes only its **spare capacity up to `TARGET_UTILISATION`** (85%),
   so `us-west` takes 350 rps (to 850 of 1,000) and `eu-west` takes 250
   (to 650 of 800);
3. whatever no region can take is reported as `shed_rps`. The edge should
   reject that part quickly (503 or a waiting room, lowest priority first)
   instead of pushing it onto a region and losing that region too.

With this plan the same incident loses only `us-east`. If `us-east` had been
carrying 900 rps, 630 rps would move and **270 rps would be shed**, and still
no other region fails.

## Trade-offs
- Shedding means some users get errors while capacity exists "somewhere"
  in theory. That is deliberate: overloading a region would fail *all* of
  its users.
- Farther regions add latency (`eu-west` is 80 ms from `us-east` here).
  Some products prefer shedding to a high-latency failover; that is a
  product decision, so make it explicit.
- The plan uses load measured before the failure. Autoscaling in the
  receiving regions can raise capacity over minutes; re-plan as it does
  instead of keeping the shed fixed.
- The real fix for the root problem is capacity: N+1 planning means each
  region keeps enough headroom that losing any one region fits in the
  others' 85%. This code protects you when that planning is wrong.

## Run
```bash
python -m unittest -v test_solution.py
```
