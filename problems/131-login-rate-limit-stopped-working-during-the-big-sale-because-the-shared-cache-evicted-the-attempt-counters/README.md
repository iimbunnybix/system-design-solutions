# 131 · Login rate limit stopped working during the big sale because the shared cache evicted the attempt counters

## Problem
An electronics retailer limits logins to 5 attempts per account per minute, counted in
its shared cache cluster. The same cache holds rendered product pages. During the Black
Friday sale the security team later found a credential-guessing run against hundreds of
accounts: thousands of guesses per account, some successful, all during peak traffic.
The limiter had not blocked a single one. Outside the sale, the same attack was blocked
after five tries.

In the simulation (cache of 1,000 entries, 1,500 pages cached per second during the
sale) the attacker gets **all 60 of 60 guesses** in one minute instead of 5.

## Root cause
The cache is configured to **evict the least recently used keys when full**, which is
right for page caching: a missing page is just rebuilt. A rate-limit counter is
different: it is state, not a copy of something stored elsewhere. Under sale traffic each
counter was pushed out within a second of being written, and the limiter read a missing
counter as "0 attempts". Memory pressure reset the counters, so the limit vanished
exactly when traffic, and attacks hidden in it, were highest.

## Solution
- **A dedicated counter store** (`CounterStore`): counters live apart from cached pages,
  so page traffic cannot touch them. In the simulation the attacker gets exactly **5**
  guesses during the sale.
- **Counters leave only when their window ends**: when the store fills up it first drops
  expired counters, never live ones.
- **Fail closed when full**: if there is still no room, new logins are refused rather
  than a live count being forgotten. Existing counters keep counting.
- In production this is a separate Redis instance (or keyspace on a separate instance)
  with `maxmemory-policy noeviction` or `volatile-ttl`, sized for the number of active
  windows, with a TTL on every counter.

## Trade-offs
- Failing closed turns a full counter store into a login outage; it needs capacity
  planning and an alert on store fullness. Some teams fail open for low-risk endpoints and
  closed for logins and payments.
- A separate store is one more thing to run. Reserving memory for counters inside the
  shared cluster (separate instance, same hardware) is a middle ground.
- Fixed windows still allow up to 10 attempts around a window boundary; a sliding window
  or token bucket tightens that, independent of where counters are stored.

## Run
```bash
python -m unittest -v test_solution.py
```
