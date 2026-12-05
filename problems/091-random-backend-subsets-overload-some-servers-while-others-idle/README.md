# 091 · Some storage servers carried 44 connections and timed out while others had only 17, though the plan assumed 30 each

## Problem
An API tier of **300 servers** talks to **100 storage backends** over
persistent connections. Connecting every API server to every backend would
mean 30,000 long-lived connections, most of them idle, so each API server
connects to a **subset of 10 backends** and spreads its requests across them.
The subset was chosen with `random.sample` when the server started.

Capacity was planned on the average: 300 × 10 = 3,000 connections over 100
backends is 30 per backend, and the dashboard for the fleet showed a
comfortable average CPU. But in a busy hour the busiest backends timed out
requests and the p99 latency of the API went up several times, while other
backends were half idle. Adding backends helped only a little, and only
until the next restart reshuffled who was hot.

Running the same setup in `solution.py` (seeded, so repeatable):

| Subsets | Busiest backend | Quietest backend | Busiest / average |
|---|---|---|---|
| Random (`naive_random_subset`) | **44** connections | **17** connections | **1.47×** |
| Deterministic (`deterministic_subset`) | 30 | 30 | 1.00× |

The busiest backend carried about 47% more traffic than the plan assumed,
and the quietest only 57% of it.

## Root cause
**Independent random choices are not balanced choices.** Each backend's
connection count is a sum of 300 independent coin flips (each with a 10%
chance), so it follows a binomial distribution with mean 30 and a standard
deviation of about 5. Across 100 backends, a few always land far above the
mean. The servers that happen to be picked more often get more connections
and therefore more requests, and the overload factor is decided by luck at
startup rather than by the capacity plan.

## Solution
**Deterministic subsetting**, as described in the "Load Balancing in the
Datacenter" chapter of Google's SRE book:

1. With 100 backends and a subset size of 10 there are 10 disjoint subsets.
   Clients are grouped into **rounds** of 10 (`client_id // 10`).
2. Every client in a round shuffles the (sorted) backend list with the
   round number as the seed, so they all see the same order.
3. Client `client_id % 10` takes its slice of that order. Within a round the
   slices never overlap and cover every backend once.
4. The next round uses a different shuffle, so the pairs of backends that
   share a client change from round to round. If one backend fails, its
   clients' load spreads over many backends instead of the same 9.

Every full round adds exactly one connection to every backend, so 30 rounds
give exactly 30 connections each. When the backend count is not a multiple
of the subset size (103 backends), a few backends are left out of each
round, but which ones changes with the shuffle: the result is 27-30
connections instead of 16-44. An unfinished last round (305 clients) leaves
backends at most one connection apart.

## Trade-offs
- **Client ids must be dense and stable** (0..N-1, e.g. a StatefulSet
  ordinal or a slot in a registry). Random or sparse ids bring the
  imbalance back.
- **Changing the backend list reshuffles subsets.** Adding or removing a
  backend changes `len(backends) // subset_size` and the shuffle input, so
  many clients get new subsets and open new connections at once. Roll such
  changes out gradually, or use a scheme designed for minimal churn
  (e.g. rendezvous-style subsetting or the ring-based approach in newer
  service meshes), at the cost of somewhat less even load.
- **Even connections are not even load** if clients send very different
  request rates. Combine subsetting with a load-aware balancer inside each
  subset (least-requests, power of two choices).
- A larger subset reduces random imbalance too, but costs connections and
  memory on every backend; deterministic subsetting gets perfect balance at
  a small subset size.

## Run
```bash
python -m unittest -v test_solution.py
```
