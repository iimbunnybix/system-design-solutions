# 088 · Origin traffic jumped when the CDN added more edge locations, although nothing on the site had changed

## Problem
A video-streaming site serves thumbnails and playlist manifests through a
CDN with a 60-second TTL. The CDN cached well (82% of requests were
edge hits), so the origin ran on a handful of servers. Then the CDN
provider expanded from 20 to 40 points of presence (POPs) near the site's
users. Latency improved, but origin requests rose by over 40%, the origin's
autoscaler added servers, and the bill went up for the same content and the
same users.

In the simulation (500 thumbnails with Zipf popularity, 500 requests per
second spread evenly over the POPs, 10 minutes, seed 7), the origin serves
**53,945** requests with 20 POPs and **77,420** with 40.

## Root cause
Every POP is an **independent cache**. A POP that has never seen an object,
or whose copy expired, fetches it from the origin itself. So each object can
be fetched once per TTL **per POP**: origin load scales with
`objects × POPs / TTL`, not with `objects / TTL`. Adding POPs splits the same
traffic into more, colder caches. The test with one hot object makes it
plain: 40 POPs asking for it at once cause 40 origin fetches.

## Solution
`shielded_request` in `solution.py` adds an **origin shield**, one mid-tier
cache that all edges use on a miss:

1. Edge hit: served at the edge, as before.
2. Edge miss: ask the shield. Only a shield miss goes to the origin.
3. The edge stores the copy only until the **shield's copy** expires (in
   HTTP terms, `max-age` minus `Age`), so a second tier does not add up to
   another full TTL of staleness.

With the shield, the origin serves **4,943** requests, a 15.7x reduction,
and the number no longer depends on how many POPs exist (identical for 20
and 40 in the tests). The origin sees each object at most once per TTL.
`naive_request` keeps the original setup for comparison.

## Trade-offs
- An edge miss now costs an extra hop to the shield, which may be far from
  the user. Put the shield near the origin (most CDNs call this "origin
  shield" or "tiered cache" and let you pick its region).
- Edge hit ratio drops slightly (from 74% to 70% here), because edges keep
  copies only for the shield's remaining TTL. The origin load, which is what
  costs money and capacity, drops far more.
- The shield is now a concentration point: if it is down, every edge miss
  fails unless the CDN falls back to the origin. Real CDNs replicate
  shields; check yours does.
- Concurrent misses for one object at the shield should be collapsed into
  one origin fetch (request coalescing, see problem 003); this model counts
  misses per second and does not simulate in-flight requests.

## Run
```bash
python -m unittest -v test_solution.py
```
