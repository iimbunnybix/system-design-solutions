# 108 · SMS provider suspended the account because the fixed-window rate limiter let twice the limit through at each minute boundary

## Problem
A delivery company sends order-status SMS through one provider. The contract
allows **1,000 messages per minute**; above that the provider rejects traffic
and, after repeated violations, suspends the account. Dozens of notification
workers share the limit through a counter in a shared store, keyed by the
current clock minute (`INCR sms:{minute}`, expiring after a minute).

After a queue outage, the backlog drained at full speed. The provider
suspended the account for an hour during the evening peak, and couriers'
"arriving now" texts never went out. The company's own dashboard showed every
minute at or below 1,000.

In the simulation, 1,500 attempts in second 59 and 1,500 in second 60 get
1,000 admitted in each clock minute: **2,000 in two seconds**. Over a day
of seeded bursty traffic the busiest rolling minute holds **2,000** messages.

## Root cause
**The limiter and the provider measured different windows.** The limiter
counted per *clock* minute and reset to zero at every boundary; the provider
counts over *any* rolling 60 seconds. A burst that straddles a boundary is
split across two counters, each under quota, while the provider sees the sum.
A fixed-window limit of N therefore guarantees only that a rolling minute
holds at most **2N**, not N.

## Solution
`SubWindowLimiter` keeps one counter per **10-second sub-window** and, before
admitting, sums the current sub-window and the previous six. Those seven
sub-windows always contain the last 60 seconds, so a rolling minute can never
hold more than the limit. It is still a handful of `INCR`/`MGET` operations
per request in a shared store, which is why it scales where a per-request log
does not.

Results: the boundary burst admits exactly **1,000**; over the bursty day the
busiest rolling minute holds at most **1,000**. The price is throughput: the
sum covers 60–70 seconds, so it is slightly conservative, admitting
**119,732** messages that day instead of 137,067.

## Trade-offs
- The popular "sliding window counter" (previous minute's count weighted by
  how much of it still overlaps, plus the current count) is cheaper but
  assumes requests were spread evenly. A burst at the very end of one minute
  followed by more traffic half-way through the next can still admit about
  **1,500** in a rolling minute (1,502 when that pattern is run through
  `max_in_any_rolling_window`). Use it when an approximate limit is fine, not against a hard
  external limit.
- Smaller sub-windows waste less capacity (the sum covers 60 s plus one
  sub-window) but cost more counters per check.
- When the provider's limit is a contract, also leave headroom (e.g. target
  90%) and handle its 429s with backoff: clocks, retries and provider-side
  counting will never match exactly.

## Run
```bash
python -m unittest -v test_solution.py
```
