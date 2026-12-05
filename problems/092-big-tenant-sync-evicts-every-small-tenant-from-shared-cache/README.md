# 092 · Every time the biggest customer ran its catalogue sync, pages for all the other customers got slow

## Problem
A B2B storefront platform serves ten customer tenants from one in-memory
LRU cache of 10,000 entries in front of the product database. Nine small
tenants each have a hot set of about 800 items that their shoppers browse;
together that is 7,200 entries, which fits easily, so their hit rate is
practically 100%.

The largest tenant then started an hourly catalogue sync that reads its
50,000 SKUs one after another through the same cache, making up half of all
reads. Each time it ran, the other nine tenants' page latency jumped, the
database's read load went up sharply, and their support teams opened
tickets about a "slow site" that the big tenant never noticed.

The simulation in `solution.py` (seed 7; 50,000 warm-up reads, then 100,000
measured reads) gives for the small tenants:

| Cache | Sync running | Small-tenant hit rate | Small-tenant database reads |
|---|---|---|---|
| Shared LRU | no | 99.99% | 6 of 100,000 |
| Shared LRU | yes | **55.92%** | **21,971** of 49,843 |
| Per-tenant quotas | yes | **99.59%** | 206 of 49,843 |

## Root cause
**A shared LRU evicts by global recency, not by owner.** The sync touches
a new key on every read, so its entries are always the most recent. Between
two reads of a small tenant's item, thousands of sync keys enter the cache
and push it out, even though the sync never reads any of those keys again
before they are evicted themselves (50,000 keys do not fit in 10,000
slots). One tenant's workload decides what every other tenant gets to
keep. This is the "noisy neighbour" problem applied to cache space.

## Solution
`QuotaLRUCache` keeps one LRU list per tenant and gives every tenant a
**guaranteed share** (`capacity // tenants`, 1,000 entries here):

1. A tenant may use more than its share while there is free space, so idle
   capacity is not wasted (the big tenant ends up with 2,800 entries: its
   own 1,000 plus the 1,800 the small tenants do not need).
2. When the cache is full, the entry to evict is the oldest entry of the
   tenant **furthest over its share**. Usually that is the tenant that is
   inserting, so a tenant that floods the cache only evicts its own keys.
3. A tenant at or below its share is never evicted to make room for
   another. When a small tenant grows back, it reclaims borrowed space
   from whoever is over.

Shares add up to at most the capacity, so whenever the cache is over
capacity some tenant must be over its share, and the eviction rule always
has a victim.

## Trade-offs
- **Equal shares are a policy choice.** Real systems often weight shares by
  plan or by measured working set; the eviction rule stays the same with
  `share[tenant]` instead of one number.
- **Borrowed space is reclaimed lazily**, one eviction per insert, so a
  small tenant returning after an idle period warms up gradually.
- **The tenant list must be known.** Unknown tenants are rejected here; a
  service with thousands of tenants would group small tenants into pools
  or give each tenant a share only while it is active.
- A per-tenant LRU does not make the sync itself efficient; it still misses
  on every read. The better fix for a bulk sync is to bypass the cache or
  use a scan-resistant policy (problem 040). Quotas still matter because
  they also protect against tenants whose hot sets are simply large.
- Separate caches per tenant would isolate them too, but waste the space
  idle tenants do not use; borrowing keeps the cache fully used.

## Run
```bash
python -m unittest -v test_solution.py
```
