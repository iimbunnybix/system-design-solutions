# 124 · Doubling the cache servers cost twice as much and left every server almost as busy as before

## Problem
The cache servers of a shop were close to their CPU limit before a sale. The team doubled them
from 10 to 20 and expected half the load on each. CPU use hardly moved, and pages became slow
at the same number of visitors as before.

Each product page reads 100 keys from the cache, in one batch per server.

## Root cause
The 100 keys of a page are spread over all servers. With 10 servers, a page asks all 10. With
20 servers, it asks 19.9 on average. So **each server still gets a request for almost every
page**; the request only contains 5 keys instead of 10.

For a cache server, receiving and answering a request costs far more than looking up one more
key. Halving the keys per request therefore saves very little. Facebook engineers described
this effect as the "multiget hole".

In a seeded test with 2,000 pages, on the busiest server:

| Setup | Requests | CPU time |
|---|---|---|
| 10 servers | 2,000 | 121 ms |
| 20 servers, keys spread over all | 1,995 | 110 ms (9% less) |
| 2 groups of 10 servers, each with all keys | 1,033 | 63 ms (48% less) |

The CPU times come from a simple cost model: 50 microseconds per request plus 1 per key.
Measure both values on your own servers.

## Solution
`scale_out_with_copy` uses the new servers as a **second complete copy**. A page goes to one
group only, chosen from the visitor ID, and asks at most 10 servers. Each server then sees
about half of the pages, which is what the team had wanted.

## Trade-offs
- Every key is stored twice, so the total cache size does not grow. If the servers are short
  of memory and not of CPU, spreading the keys is the right choice.
- Each change must be written to or deleted from all groups, otherwise visitors in different
  groups see different values.
- A new group is empty at first and sends many reads to the database. Fill it before use (see
  problem 064).
- The problem only affects pages that read many keys at once. A test shows that spreading the
  keys works well when each page reads one key.
- Another way is to store the data that one page needs under one key, or on one server. That
  helps even more but makes updates harder.

## Run
```bash
python -m unittest -v test_solution.py
```
