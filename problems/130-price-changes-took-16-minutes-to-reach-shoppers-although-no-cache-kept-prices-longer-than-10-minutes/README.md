# 130 · Price changes took 16 minutes to reach shoppers although no cache kept prices longer than 10 minutes

## Problem
An online electronics shop serves prices through three caches: an in-memory cache in the
product API (TTL 600 s), the CDN (300 s) and the shopper's browser (60 s, via
`Cache-Control: max-age`). The team's rule of thumb was "a price change is live within
10 minutes, the longest TTL".

During a flash sale, merchandisers cut a TV's price and announced it on social media.
Shoppers following the link kept seeing the old price for a quarter of an hour, support
was flooded with "the price is wrong" chats, and some shoppers who had already paid the
old price demanded refunds of the difference. In the simulation a price changed at
second 1 was still shown to a shopper at second 957, **956 seconds** after the change.

## Root cause
Each layer, on a miss, fetched from the layer below and kept the answer for **its own
full TTL counted from the moment it fetched**. It did not know how old the value already
was. In the worst case:

1. The app cache reads the price from the database at second 0 (keeps it until 600).
2. A CDN edge misses at second 599 and gets that 599-second-old value; it keeps it until
   899.
3. The shopper's browser misses at second 898 and keeps the value until 958.

The ages add up, so the bound is the **sum** of the TTLs (960 s), not the largest one.
Over 300 random traffic patterns in the tests the worst stale view was 932 s.

## Solution
Pass the value's age down with it, as HTTP does with the `Age` header:

- Each value carries `origin_time`, when it was read from the database.
- `AgeAwareCacheLayer` treats a value as fresh only while `now < origin_time + ttl`,
  whichever layer fetched it, so a value that was 100 s old when the CDN got it is kept
  for 200 s, not 300 s.
- A value already older than the layer's TTL (because a layer below has a longer TTL) is
  returned for this request but **not stored**.

Now no layer serves a value older than its own TTL, so a price change is visible
everywhere in under 600 s, the longest TTL. In the worst-case traffic above the shopper
never sees the old price, and over the same 300 random traffic patterns the worst stale
view was 597 s.

## Trade-offs
- More misses: outer layers cache a value only for its remaining lifetime, so an old
  value from the app cache is fetched again sooner by the CDN. Keep the inner TTLs short
  if the outer layers take most of the traffic.
- Every layer must honour the age. Real CDNs and browsers do this through the `Age`
  header, but only if the app sets it (or sends `Expires` as an absolute time) on
  responses served from its own cache.
- The longest TTL is still the bound. For prices that must change at once, purge the CDN
  and the app cache on write, and give browsers a short `max-age` or revalidation with
  `ETag`.
- Alternative: one shared TTL budget split between layers (e.g. 60/120/240 s) keeps the
  sum under the target without age propagation, but every layer then caches less.

## Run
```bash
python -m unittest -v test_solution.py
```
