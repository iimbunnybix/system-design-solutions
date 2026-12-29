# 140 · One shard ran out of disk while the cluster was a third empty, because tenants were placed by hash and could not be moved

## Problem
A B2B invoicing SaaS keeps each customer (tenant) on one of 8 database shards of
1,000 GB each. The shard was chosen at signup with `hash(tenant_id) % 8`. Over a year,
three customers grew from a few GB to 400-500 GB each. Two of them happened to hash to
shards that already held other large tenants. The disk alert on shard 5 fired, then
writes for every tenant on that shard started failing with "disk full", while the
dashboard showed the cluster as a whole at 64% used. There was no way to move the big
customer, or anyone else, off shard 5: the hash decided the shard and nothing could
override it.

The simulation in this folder uses 300 tenants with seeded, long-tailed signup sizes
(Pareto, 5 GB minimum) plus the three grown customers, 5,124 GB in total:
- Hash placement puts **909 GB** on shard 4 and **1,033 GB** on shard 5 (more than the
  disk holds), while shard 6 holds only **314 GB**.

## Root cause
- **A hash balances tenant counts, not tenant sizes.** With long-tailed sizes a few
  large tenants decide how full a shard is, and where they land is luck.
- **Placement is a pure function of the tenant id.** Moving a tenant would mean
  changing the hash for everyone; there is nowhere to record "tenant-120 now lives on
  shard 2". Growth after signup can never be corrected.

## Solution
`TenantDirectory` and `rebalance()` in `solution.py`:
1. **A directory, not a formula.** A small table maps each tenant to its shard (in a
   real system: a replicated table that the routing layer caches). Routing looks the
   tenant up instead of hashing it.
2. **Size-aware placement for new tenants.** `add_tenant` places each new tenant on the
   least-full shard. A tenant too big for any shared shard (above the 85% high-water
   mark on its own) is refused, because it needs a dedicated shard.
3. **Rebalancing moves the smallest tenants.** Placement at signup cannot predict
   growth: even with the directory, the grown customers push shards 1 and 5 above 90%.
   `rebalance` walks every shard above 85% and moves its smallest tenants, one by one,
   to the least-full shard that stays under 85%, until the shard is back under the
   mark. Small tenants copy in seconds, and the big customer, whose data is the most
   expensive to move, stays where it is.

Same data: **33** small tenants (each under 8 GB, **185 GB** in total) are moved, every
shard ends at or below 849 GB (85%), and none of the three big customers is moved.

## Trade-offs
- The directory is a critical dependency: every request needs it. It must be
  replicated and cached, and a stale cached entry must be detected (the old shard
  answers "moved", see problem 026 on stale shard maps).
- Moving a tenant is a live data migration: copy, catch up on changes, briefly block
  writes, flip the directory entry (problem 044 covers losing writes during a move).
  Moving many small tenants means many migrations; moving one big tenant means one long
  one. Smallest-first trades more moves for less copied data and lower risk each.
- Greedy smallest-first is not optimal bin packing, and a shard can be left a little
  under the mark rather than exactly at it. That is fine for a background job.
- Alternatives: give very large tenants their own shard (or their own database), or
  shard large tenants' data internally by a second key; hash placement is still fine
  when tenants are of similar size.

## Run
```bash
python -m unittest -v test_solution.py
```
