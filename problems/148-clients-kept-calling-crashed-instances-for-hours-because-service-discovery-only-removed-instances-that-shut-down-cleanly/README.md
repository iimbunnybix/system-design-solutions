# 148 · Clients kept calling crashed instances for hours, because service discovery only removed instances that shut down cleanly

## Problem
A travel site's pricing service runs 10 instances behind client-side
load balancing: every caller (search, checkout, the partner API) asks the
service registry for the list of pricing addresses and spreads its calls
over them. One night a bad kernel update made three hosts panic and reboot
into a broken state. Their instances never came back, but for the rest of
the night and most of the next morning their addresses were still in the
registry. Callers kept sending them a share of traffic: searches showed
"price unavailable", checkouts failed on retry budgets, and partners saw
error rates that breached their SLA. Deploys had never shown the problem,
because instances stopped by a deploy disappeared from the registry at once.

In the tests 10 instances take 10 requests per second and 3 of them crash.
In the following hour **10,800 of 36,000 calls fail** (30%), and the crashed
addresses stay registered until the 24-hour TTL runs out.

## Root cause
Removal from the registry depended on the instance cooperating. Each
instance registered once at start-up with a 24-hour TTL and deregistered in
its shutdown hook. A clean stop runs the hook; a kernel panic, an OOM kill,
a power loss or a network partition does not. The registry had no way to
tell a live instance from a dead one, because nothing the instance did
after start-up reached it. The 24-hour TTL was the only safety net, and it
was sized for "forget instances eventually", not for failure detection.

## Solution
- **Registration is a lease** (`lease_setup`): the registry keeps an
  address for 30 seconds, and every live instance renews it with a
  heartbeat every 10 seconds (`Fleet.tick`). A dead instance cannot renew,
  whatever way it died, so it drops out within one lease. In the test the
  three crashed addresses vanish 25 seconds after the crash and the hour
  ends with **75 failed calls** instead of 10,800. Clean shutdowns still
  deregister at once.
- **Clients eject failing addresses** (`EjectingClient`): after 3
  connection failures in a row an address is skipped for 30 seconds. This
  covers the gap before the lease expires: with both fixes the hour has
  **9 failed calls**, 3 per crashed instance. It never ejects every
  address, so a client-side mistake cannot become a full outage.
- Ejection on its own is not enough: with the old 24-hour registration it
  keeps probing the dead hosts every 30 seconds, **366 failures** in the
  hour. The registry must still learn the truth.

## Trade-offs
- Heartbeats cost registry load: 10 instances every 10 seconds is trivial,
  thousands of instances across many services need a registry built for it
  (etcd/Consul sessions, ZooKeeper ephemeral nodes, Kubernetes endpoints
  driven by readiness).
- A shorter lease removes dead instances faster but also removes live ones
  during a GC pause or a short network blip. Keep the lease at about three
  heartbeat intervals so one lost heartbeat does not evict anyone.
- If the registry itself is unreachable, clients should keep using their
  last known list rather than an empty one; an empty list is an outage.
- A heartbeat only proves the process is alive, not that it can serve
  (problem 085). Outlier ejection based on real request results and
  readiness checks cover instances that are up but broken.
- Retries to a different instance (problem 060) hide most of the remaining
  failures from users, at the cost of extra load while the lease runs out.

## Run
```bash
python -m unittest -v test_solution.py
```
