# 132 · Checkout failed for everyone while only the report endpoint was broken because one circuit breaker guarded the whole service

## Problem
An online shop's checkout service calls the billing service for two things: `charge`
(take the payment) and `report` (heavy month-end statements for merchants). The client
library wraps every call to billing in a circuit breaker: after at least 10 calls, if half
of the last 20 failed, it rejects calls for 30 seconds, then lets one trial call through.
At month end the report endpoint started timing out on every call because of a slow
query. Within seconds customers could not pay: checkout showed "payment unavailable" for
an hour, although `charge` itself never failed once.

In the simulation (60% report calls, all failing) only **4 of 600 charge calls succeed**
in five minutes: the trial calls after each open period that happened to be charges.

## Root cause
The breaker was **keyed by service**, not by what was failing. It counted the report
failures and the charge successes in one window. With reports making up most of the
traffic at month end, the failure ratio crossed 50% and the breaker opened, rejecting
every call to billing, healthy ones included. Each trial call after 30 seconds was more
likely a report, which failed and re-opened the breaker. On a normal day (10% reports)
the same broken endpoint never pushed the ratio past 50%, which is why the design
looked fine for months.

## Solution
- **One breaker per (service, endpoint)** (`PerEndpointClient`): breakers are created
  on first use and record only their own endpoint's outcomes.
- The broken report endpoint is still cut off quickly (its own breaker opens after 10
  failures), protecting billing and the callers' threads, while **every charge call
  succeeds**.
- The breaker itself is unchanged: minimum call count, failure ratio, one trial call when
  half-open.

## Trade-offs
- Per-endpoint breakers need more calls each to reach the minimum, so a rarely used
  endpoint reacts more slowly. Group endpoints that share a failure mode (same database,
  same pool) under one breaker; split the ones that do not.
- If the whole service is down, every endpoint breaker has to trip separately; a
  service-level health signal (or a breaker on connection errors only) can complement
  them.
- High-cardinality keys (e.g. per URL with IDs in it) would create unbounded breakers;
  key by route template, not raw path.
- A breaker does not fix the shared resources behind it: if reports exhaust billing's
  database connections, charges fail for real. Bulkheads (separate pools) are the
  matching fix on the server side.

## Run
```bash
python -m unittest -v test_solution.py
```
