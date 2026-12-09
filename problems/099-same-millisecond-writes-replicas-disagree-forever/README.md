# 099 · Two replicas showed different emails for the same user for weeks, and repair jobs never fixed it

## Problem
A user-profile store is replicated across three regions (EU, US, AP), each
accepting writes locally. Conflicts are resolved with last-write-wins (LWW):
every write carries the millisecond it was made, and a replica replaces its
value only when an incoming write has a strictly larger timestamp. A nightly
anti-entropy job exchanges all writes between regions to repair drift.

Support tickets reported users whose profile "flipped" depending on which
region served the page: the EU showed one email, the US another. The repair
job ran every night and reported success, yet the same keys stayed
different. They were all keys that had been edited from two regions almost
at once (a user on a laptop and a phone, or a user and a backend sync job).

In the simulation (`simulate`: 10,000 keys, each written by two of the three
replicas at a random millisecond inside a 20 ms window, replicated in a
random order per replica, then a full anti-entropy pass), **518 keys (about
5%) stay different forever** with the original rule.

## Root cause
**Equal timestamps had no tie-breaker.** With the rule
`incoming.timestamp > current.timestamp`, two writes in the same
millisecond are "equal", so a replica keeps whichever it received first.
The region that accepted a write locally always sees its own write first,
so each region keeps its own value. Anti-entropy re-sends the other write,
but it is still not "newer", so it is ignored every night. (Using `>=`
does not help either: each replica then takes the *other* write and the
values just swap.)

This is different from clock skew (problem 022): the clocks here are
correct; the bug is that the order between writes is only a partial order,
and each replica completes it differently.

## Solution
Give every write a **unique, totally ordered version** and compare whole
versions: `(timestamp_ms, node_id, sequence)`.

- `timestamp_ms` keeps the usual "newer wins" meaning.
- `node_id` breaks ties between nodes in the same millisecond. Any fixed
  rule works, as long as every replica uses the same one.
- `sequence` is a per-node counter, so two writes on one node in the same
  millisecond are ordered too, and no two writes ever compare equal.

Every replica now computes the same maximum over the same set of writes,
whatever order they arrive in, so replicas converge once they have
exchanged writes. In the simulation, **0 keys diverge**.

## Trade-offs
- The tie-break is arbitrary: the write from node "us" beats "eu" in the
  same millisecond, regardless of which user action was really later. LWW
  always drops one concurrent write; this only makes the choice consistent.
- If losing a concurrent write is unacceptable (carts, counters), use
  version vectors to detect concurrency and merge, or CRDTs (problem 006).
- Node ids must be unique and stable; a reused id with a reset sequence can
  create two different writes with the same version.
- Clock skew still matters for which write wins across milliseconds; pair
  this with a hybrid logical clock (problem 022), whose stamps already
  include a node id for exactly this reason.

## Run
```bash
python -m unittest -v test_solution.py
```
