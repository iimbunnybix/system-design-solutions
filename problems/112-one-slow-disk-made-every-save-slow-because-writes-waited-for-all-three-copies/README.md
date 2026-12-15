# 112 · One slow disk made every save slow because writes waited for all three copies

## Problem
A document editor keeps three copies of each document on different servers.
One morning every save took about 0.2 seconds instead of a few milliseconds,
and some failed. Two of the three servers were perfectly healthy; the third had
a failing disk. Keeping three copies was meant to make the system *survive* one
bad server, but instead any one bad server slowed down everybody.

The simulation runs 20,000 saves; in the failing case one disk is 40 times slower:

| Cluster | Waits for | Median | 99th percentile | Failed saves |
|---|---|---|---|---|
| Healthy | all 3 | 5.6 ms | 205.3 ms | 0 |
| Healthy | 2 of 3 | 5.0 ms | 5.9 ms | 0 |
| One failing disk | all 3 | 201.4 ms | 1000.0 ms | 238 |
| One failing disk | 2 of 3 | 5.4 ms | 204.0 ms | 0 |

## Root cause
The coordinator confirmed a save only after **all** copies had answered. The
caller therefore always waited for the *slowest* of three servers, and the save
failed if a single one did not answer. Each additional copy made this worse,
because more servers means a higher chance that one of them is slow right now.
That is why even the healthy cluster had a slow 99th percentile: each server
pauses for 200 ms in 1% of saves, and any of the three pauses was enough.

## Solution
`QuorumCoordinator` still sends each write to all three servers, but:
- **The caller waits for a majority (2 of 3).** The wait is as long as the
  second-fastest answer, so one slow or stopped server is not noticed.
- **A majority, not just one.** Any two majorities of three servers share at least
  one server, so a reader that also asks two servers finds the newest confirmed
  save. A smaller quorum is refused with `ValueError`.
- **The third copy is not forgotten.** Servers that did not answer in time are
  listed in `needs_repair` with the documents they missed, for a background job
  to copy. Without this, documents would quietly stay at two copies.

## Trade-offs
- Immediately after confirmation only two copies may exist. If both of those
  servers are lost before the third catches up, the save is lost.
- Readers must also ask two servers and use the newest version. Reading from one
  server can return the old document.
- One failing server no longer hurts users, so it is easily overlooked. Alert on
  the size of `needs_repair` and on each server's own latency.
- With a failing disk the 99th percentile is still 204 ms: only two healthy
  servers remain, so a pause on either one is visible again. Five copies with a
  quorum of three tolerate more, at a higher storage cost.
- A save that reports failure may still exist on one server and appear later. A
  retry must therefore be safe to repeat.

## Run
```bash
python -m unittest -v test_solution.py
```
