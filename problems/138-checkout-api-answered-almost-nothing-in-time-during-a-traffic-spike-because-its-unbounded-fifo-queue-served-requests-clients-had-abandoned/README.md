# 138 · Checkout API answered almost nothing in time during a traffic spike, because its unbounded FIFO queue served requests clients had abandoned

## Problem
A flash sale sent checkout traffic about 50% above what the checkout API could handle.
Instead of serving its full capacity and turning the rest away, the API answered almost
nothing in time: the mobile app's 1-second timeout fired on nearly every checkout, users
tapped "Pay" again, and the payment page stayed broken for close to half a minute *after*
traffic had dropped back to normal. CPU was at 100% the whole time and dashboards showed
the servers "processing" thousands of requests per second.

## Root cause
Requests waited in an unbounded first-in-first-out queue in front of the workers. Once
arrivals exceed capacity, the queue grows without limit and so does the wait. As soon
as the wait passed the client timeout, every request the server finished belonged to a
client that had already given up: the server was busy, but its **goodput** (useful
answers) was close to zero. After the spike, the backlog still had to be worked off,
request by stale request.

Simulated with one worker at 10 ms per request (100 req/s), 30 s at 150 req/s and then
60 s at 50 req/s:
- During the spike only **298 of 4,500** requests were answered within 1 s; 4,202 were
  processed for nobody.
- Requests arriving up to 28 s after the spike ended (at second 58) were still answered
  late.
- Over the whole run, 1,897 of 7,500 requests were answered in time.

## Solution
`bounded_serve()` applies two rules:
- **Bounded queue, fast rejection.** The queue holds at most 50 requests, the number that
  can be served in half the client timeout. Anything beyond that is refused immediately
  (an HTTP 503 with `Retry-After`), which the client sees in milliseconds and can retry,
  instead of after a wasted second.
- **Deadline check before work.** A queued request that could no longer finish before its
  caller's timeout is dropped instead of processed, so the worker always spends its time
  on a request that can still succeed.

Same traffic: **3,050** answers in time during the spike (the worker runs at full
capacity), **6,050** over the whole run, **0** answered too late, 1,450 rejected quickly,
and normal traffic is never rejected.

## Trade-offs
- The server needs to know the client's deadline. A fixed timeout works for one known
  client; otherwise propagate the deadline in a header (see backend-api-solutions problem 008,
  deadline propagation) and check it at every hop.
- Rejected users still need a good experience: retries with backoff and jitter, a
  "high demand, retrying" message, or a waiting room for planned sales.
- Under sustained overload some systems serve the newest requests first (adaptive LIFO)
  or use CoDel-style queue delay targets; both keep latency low at the cost of fairness.
- A bounded queue sheds load *after* it reaches the server; priority-based shedding
  (problem 016) decides *which* requests to drop, and autoscaling adds capacity, but too
  slowly for a spike measured in seconds.

## Run
```bash
python -m unittest -v test_solution.py
```
