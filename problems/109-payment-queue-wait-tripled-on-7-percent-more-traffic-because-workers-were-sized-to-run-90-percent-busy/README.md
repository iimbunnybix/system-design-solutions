# 109 · Payment authorisations waited 3x longer on sale day after only 7.5% more traffic because the pool was sized to run 90% busy

## Problem
A payment-authorisation service runs a pool of worker threads; each
authorisation takes about 20 ms of work. The capacity plan for the yearly
sale took the forecast peak of 2,000 requests/s, worked out that this keeps
40 workers busy on average, and added "10% headroom" by sizing the pool so
workers would be 90% busy: **45 workers**.

On sale day traffic peaked at 2,150 requests/s, only 7.5% above forecast.
Workers went from 89% to 96% busy, which looked fine on the CPU dashboard,
but the time requests spent queueing for a free worker tripled: in the
queueing model the p99 wait rose from **14.1 ms to 42.2 ms**, and in a
seeded simulation of 200,000 requests from 16.6 ms to 63.8 ms. Checkout
calls to the service timed out and retried, adding even more load, and the
team had to scale the pool by hand mid-sale.

Even at the forecast peak, the plan already missed the team's own target of
"p99 queueing wait under 10 ms".

## Root cause
Utilisation is not a latency budget. When requests arrive at random, the
chance that every worker is busy and the length of the queue grow roughly
like `1 / (1 - utilisation)`, so the curve is flat at 50-70% and nearly
vertical above 90%. With 45 workers the chance that an arriving request has
to wait at all went from 34% to 68%. A plan that says "run 90% busy" sits
on the steep part of the curve, where a small forecast error has a large
effect on latency.

## Solution
`workers_for_wait_target` sizes the pool from the latency goal instead:
- It models the pool as an M/M/c queue (random arrivals, random service
  times, `c` identical workers) and uses the **Erlang C** formula
  (`probability_of_waiting`) to get the chance a request has to wait.
- In that model the wait is either 0 or exponential, so the p99 wait has a
  closed form (`wait_percentile_seconds`).
- It starts at the smallest pool that keeps up and adds workers until the
  p99 wait meets the target. For 2,150 requests/s that is **50 workers**
  (p99 wait 8.8 ms in the model, 10.1 ms in the simulation), running 86%
  busy. 49 workers would miss the target.
- `simulate_waits` replays a seeded queue so the formula can be checked
  against what a real FIFO queue does; the tests compare both.

The utilisation that meets the target is an output of the calculation, not
an input, and it changes with pool size: big pools can run hotter than small
ones for the same wait.

## Trade-offs
- M/M/c assumes random (Poisson) arrivals and exponential service times.
  Bursty traffic or a heavy tail of slow requests makes the real wait worse
  than the model, so measure the real service-time distribution and keep
  checking with a simulation or a load test.
- The model only covers queueing for a worker. Downstream limits (database
  connections, a card network's rate limit) can saturate first.
- The forecast is still a guess. Size for the forecast plus an error
  margin on traffic, not a margin on utilisation, and pair the pool with
  autoscaling on queue wait time rather than CPU.
- Timeouts and retries are not modelled; under overload they add load
  exactly when the queue is longest, which is a reason to stay off the
  steep part of the curve.

## Run
```bash
python -m unittest -v test_solution.py
```
