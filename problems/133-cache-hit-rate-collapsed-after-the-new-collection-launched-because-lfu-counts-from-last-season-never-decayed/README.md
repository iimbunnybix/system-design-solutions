# 133 · Cache hit rate collapsed after the new collection launched, because LFU counts from last season never decayed

## Problem
A fashion retailer caches rendered product pages in front of its catalog service, using
least-frequently-used (LFU) eviction because "popular products should stay cached". When
the spring collection launched, catalog-service load jumped and product pages for the new
collection became slow, exactly when marketing sent its launch email. The cache was not
too small: it had room for every new product. Yet the cache's hit rate for launch traffic
was close to zero, and the catalog service had to be scaled up by hand for days.

## Root cause
**LFU counts only ever grew.** Last season's products had been viewed hundreds of times
each, so their entries held large counts long after nobody viewed them. A newly cached
product entered with a count of 1, which made it the least frequent entry in the cache,
so the next new product evicted it. The new products kept evicting each other while the
stale entries never left. In the reproduction (a 50-entry cache; 50 old products viewed
400 times each, then 40 new products viewed in turn 10,000 times), the hit rate for the
launch traffic is **0%** and 49 of the 50 slots still hold last season's products. The
same launch traffic on an empty cache hits more than 99% of the time.

## Solution
- `AgingLfuCache` **halves every count** after every `capacity × 10` accesses
  (`age_counts`). Popularity that is not renewed loses half its weight each period, so a
  count of 400 reaches 0 after nine periods, and entries are ranked by *recent*
  frequency.
- Halving keeps the order among items that are still popular, so a frequently viewed
  product still beats a one-off request (tested).
- In the reproduction, the launch traffic hits 84.6% of the time overall; after the first
  1,560 requests every request is a hit, and all 40 new products are cached.

## Trade-offs
- The aging period is a tuning knob: shorter periods react faster to new trends but forget
  popular items during short lulls; longer periods are more stable but slower to recover.
- Halving touches every entry, which is O(n) per period; production caches age a compact
  frequency sketch instead of the entries (TinyLFU uses a count-min sketch with periodic
  reset) and combine it with a small LRU "window" so brand-new items get a chance
  (W-TinyLFU, used by Caffeine).
- Plain LRU has no stale-count problem but is flushed by one-off scans (see problem 040);
  aged LFU is the usual middle ground.
- Eviction here scans all entries to find the minimum, which is fine for a sketch of the
  idea; real implementations use frequency buckets for O(1) eviction.

## Run
```bash
python -m unittest -v test_solution.py
```
