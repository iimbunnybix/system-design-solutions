# 119 · Rate limiter memory grew with attack traffic because the sliding log stored every request, including rejected ones

## Problem
A public API limits each API key to 1,000 requests per hour. The limiter ran on a shared Redis
cluster and kept, for every key, a sorted set of request timestamps from the last hour: add
the new timestamp, trim entries older than an hour, count what is left.

During a credential-stuffing attack, a few hundred keys sent 20 requests per second each. The
Redis cluster's memory climbed until it started evicting keys, the limiter began failing open,
and the attack reached the login service. Separately, partners complained that a key that
went slightly over its quota stayed blocked all day instead of getting its 1,000 requests per
hour.

In the tests, one key flooding at 20 requests per second for an hour leaves **72,000** stored
timestamps. A key sending 2,000 requests per hour for 3 hours gets **1,000** requests through in
total, not 1,000 per hour. After a flood stops, the key gets only **3** of 360 calm requests
through in the next hour.

## Root cause
The log recorded every attempt **before** deciding, so rejected requests were stored too.
That has two effects:

- Memory is proportional to the traffic a client sends, not to the limit. An attacker
  controls how much memory the limiter uses.
- Rejected attempts count against the window. A client sending faster than the limit always
  has more than 1,000 entries in the last hour, so it is rejected forever, and a flood keeps
  blocking the key for up to an hour after it stops.

Even if rejected attempts were not logged, a sliding log needs memory proportional to the
limit for every active key, which is expensive at 1,000 entries per key across many keys.

## Solution
A **sliding window counter**: each key keeps only the request count of the current fixed
window and of the previous one. The number of requests in the last hour is estimated as

```
previous_count × (share of the previous window still inside the last hour) + current_count
```

- Memory is 2 counters per key whatever the traffic (a test checks this during the flood).
- Only allowed requests are counted, so a flood is capped at exactly 1,000 and the key
  recovers as the window slides: 359 of 360 calm requests pass in the hour after the flood.
- A client at 2,000 requests per hour gets 1,000 per hour (3,000 over 3 hours).
- Traffic under the limit is never rejected, and a burst across a window boundary gets 1,028
  requests through, close to the limit, where a plain fixed window would allow 2,000.

## Trade-offs
- The estimate assumes the previous window's requests were evenly spread, so it can be a few
  percent off (1,028 instead of 1,000 in the boundary test). If the limit must be exact, a
  sliding log that stores only *allowed* requests is exact, at O(limit) memory per key.
- A token bucket (two numbers per key: tokens and last refill time) is the other common O(1)
  choice and also allows controlled bursts.
- In Redis, the read-and-increment must be atomic (a Lua script or `MULTI`), or concurrent
  requests can all pass the check before any of them increments.
- Decide in advance whether the limiter fails open or closed when its store is unavailable;
  here it failed open by accident.

## Run
```bash
python -m unittest -v test_solution.py
```
