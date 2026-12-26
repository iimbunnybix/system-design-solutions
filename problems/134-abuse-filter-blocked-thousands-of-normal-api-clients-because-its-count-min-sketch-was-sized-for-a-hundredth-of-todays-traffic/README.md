# 134 · Abuse filter blocked thousands of normal API clients, because its count-min sketch was sized for a hundredth of today's traffic

## Problem
A public API's gateway blocks clients that send more than 1,000 requests a minute. To
avoid keeping an exact counter for every client, it counts with a count-min sketch that
was configured years ago, when the API had about a hundred clients: 64 counters in each of
2 rows. After a partner integration brought in thousands of new clients, the filter
began blocking normal traffic in waves. Within an hour every client was being rejected
with 429, including the shop's own mobile app, and the on-call engineer had to disable
abuse protection entirely while real abusers were still active.

## Root cause
A count-min sketch **never under-counts, but every counter also holds the counts of all
other keys hashed to it**. The expected noise per counter is roughly total traffic
divided by width. The sketch's size was never revisited as traffic grew. In the
reproduction, one minute of traffic (10,000 normal clients sending 5–30 requests each,
plus 5 abusers sending 5,000) totals 200,154 requests across 64 counters per row: every
counter holds thousands, the lowest estimate for any client is 1,877, a client that sent
5 requests is estimated at 2,788, and **all 10,000 normal clients are flagged**.

## Solution
- **Size the sketch from the error you can accept** (`sketch_dimensions`): width =
  ⌈e · N / max_overcount⌉ and depth = ⌈ln(1/δ)⌉ guarantee that an estimate is more than
  `max_overcount` too high with probability at most δ, for N total increments. Sizing for
  twice today's traffic (N = 400,000), an over-count of at most 100 and δ = 0.001 gives
  10,874 × 7 counters (about 76,000 integers, still far less than per-client state for a
  growing client base).
- **Conservative update**: when adding, raise each of the key's counters only up to the
  key's new estimate, never further. Counters already inflated by other keys are left
  alone, which lowers the over-count without ever under-counting (tested against plain
  updates).
- Hash with `hashlib.blake2b` and a per-row salt, not `hash()`, which is salted per
  process and would give each gateway node different counters.
- In the reproduction, only the 5 abusers are flagged and the worst over-count for any
  client is 16 requests.

## Trade-offs
- The size depends on N, so it must be revisited as traffic grows: alert when the
  minute's total exceeds what the sketch was sized for, or reset per window (as here,
  one sketch per minute) so N stays bounded.
- A sketch only answers "how many for this key"; to list heavy hitters without asking
  about every client, pair it with a small heap of top candidates (or use Space-Saving /
  Misra-Gries), see problem 056 for merging top-k across shards.
- For a hard decision such as blocking, confirm candidates with an exact counter kept
  only for keys the sketch flags; that bounds memory and removes false blocks entirely.
- If the number of active clients is modest, an exact dictionary per minute may be
  simpler and cheap enough; sketches pay off at millions of keys.

## Run
```bash
python -m unittest -v test_solution.py
```
