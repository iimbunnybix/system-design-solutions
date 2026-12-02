# 085 · One checkout host with a dying disk failed 1 in 10 orders for hours while every health check stayed green

## Problem
A checkout API runs on four hosts behind a round-robin load balancer that
polls each host's `/health` endpoint. One host's disk started to degrade:
`/health` (which only returns a static 200) kept passing, but about 40% of
real requests on that host timed out. The balancer kept giving it a quarter
of all traffic. Dashboards showed a fleet-wide error rate above 10%, every
host "healthy", and on-call spent hours hunting a code bug while customers
saw failed payments.

In the reproduction (3 hosts failing 0.5% of requests, one gray host failing
40%, 60,000 requests over 10 minutes of fake time, fixed seeds) round robin
sends the gray host **15,000** requests and **6,354** requests fail
(**10.6%**).

## Root cause
The balancer judged hosts only by an active health check that does not
exercise the code path that was failing. This is a **gray failure**: the
host is up as far as the probe can tell, but broken for real work. The
balancer had a much better signal, the outcome of every real request it
proxied, and threw it away.

## Solution
`OutlierDetectingBalancer` adds **passive outlier detection** on top of the
health check (the same idea as Envoy outlier detection or NGINX
`max_fails`):

1. For every host it keeps the outcomes of the last 20 real requests.
2. Once that window is full, a host whose error rate is above 20% is
   **ejected**: it is skipped by round robin. Healthy hosts fail well under
   1%, so this threshold separates them clearly, and requiring a full window
   stops one unlucky timeout from ejecting a host.
3. Ejection lasts 30 s, doubling on every relapse (30, 60, 120, 240 s, capped
   at 300 s). The window is cleared, so a host that recovered comes back on
   fresh evidence, while one that is still sick is re-ejected after 20
   requests and stays out longer each time.
4. At most half the fleet can be ejected at once. When every host fails at
   the same time the cause is usually shared (overload, a broken
   dependency), and ejecting most hosts would overload the rest.

Result on the same traffic: the gray host serves **100** requests (5
ejections × 20 probe requests), **389** requests fail (**0.65%**, the
healthy hosts' own error rate plus the probes), and no healthy host is ever
ejected.

## Trade-offs
- Passive detection needs failures to happen first: every return from
  ejection costs about 20 real requests on a sick host. Retrying idempotent
  requests on another host hides those from users.
- It only sees errors, not slowness. A host that answers slowly but
  successfully needs latency-based detection (compare each host's p99 with
  the fleet's), which is harder to tune.
- The 20% threshold is fixed. Comparing each host against the fleet median
  (success-rate outlier detection) adapts better when the normal error rate
  varies by endpoint.
- With the 50% cap, a 1-host pool can never eject anything and a 2-host pool
  can eject only one host.
- Better health checks (a deep check that writes to the disk) would also have
  caught this case, but deep checks miss other gray failures and can take a
  whole fleet down when a shared dependency blips; passive detection
  complements them.

## Run
```bash
python -m unittest -v test_solution.py
```
