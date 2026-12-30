# 142 · Every request timed out while the database was merely slower, because a fixed concurrency limit let too many requests wait

## Problem
A catalog API protects its database with a concurrency limit: at most 200
requests in flight, the rest rejected at once with 503. The number was
chosen from a load test when the database handled about 2,000 queries a
second. Clients (the web front end) give up after 250 ms.

During a storage incident the database slowed to about 500 queries a
second, a quarter of normal but still working. The API, however, went to
**zero** successful requests. Dashboards showed it at full concurrency and
the database fully busy, but every response arrived after the client had
already timed out, so all that work was wasted. Only when the database
recovered did traffic come back.

The tests replay 240 seconds at 1,500 requests a second: 60 s healthy,
120 s degraded, 60 s healthy. With the fixed limit, latency during the
degraded window is **0.4 s** and **0 of 180,000** requests succeed, although
the server completes 60,000 of them.

## Root cause
Little's law: requests in flight = throughput x latency. With the limit
always full (more arrivals than the database can serve), latency =
limit / throughput. At 2,000 per second, 200 in flight is 0.1 s each; at
500 per second the same 200 in flight is 0.4 s each, past the client
timeout. A fixed limit is only right for one backend speed. When the
backend slows, the limit lets more work queue than can finish in time, and
the server spends all its capacity on requests whose clients are gone.

## Solution
`next_limit_aimd` adjusts the limit once a second from observed latency,
the same additive-increase / multiplicative-decrease rule TCP uses for its
congestion window:
- latency above the **0.1 s target**: halve the limit (fast back-off);
- otherwise: add 10 (slow probing for more capacity);
- bounded between 5 and 1,000.

In the same replay the limit falls from 800 to around 30-60 within three
seconds of the slowdown. Latency then stays between 0.06 and 0.12 s, the
1,000 excess requests a second get an immediate 503 the client can retry
or fall back on, and **58,500** requests succeed during the degraded
window instead of 0. When the database recovers, full traffic is served
again immediately, since 50 in flight at 0.02 s each already allows 2,500
a second.

## Trade-offs
- AIMD saws up and down around the right value, so latency varies within
  a band; gradient-based limiters (Netflix's concurrency-limits library,
  Vegas-style algorithms) settle more smoothly but are harder to reason
  about.
- The target latency must sit below client timeouts with margin, and
  latency measured over a second reacts with a delay. While traffic is
  light the limit drifts up to the maximum (800 here) because nothing
  pushes back, which is why the first seconds of the slowdown still fail.
- Rejecting requests is only useful if clients handle 503 well (backoff,
  cached fallback); otherwise retries add load. Prioritising which
  requests to keep is a separate layer (see the load-shedding problems).
- The model is a steady-state fluid model per second; real queues have
  bursts and variable request costs.

## Run
```bash
python -m unittest -v test_solution.py
```
