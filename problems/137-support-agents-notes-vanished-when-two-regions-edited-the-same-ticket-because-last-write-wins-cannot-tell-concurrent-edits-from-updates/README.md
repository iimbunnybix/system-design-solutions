# 137 · Support agent's notes vanished when two regions edited the same ticket, because last-write-wins cannot tell concurrent edits from updates

## Problem
A helpdesk serves agents in Mumbai and Dublin from a multi-region database: each region
writes to its local replica and replication runs in the background, usually within a
second or two. Conflicting versions of a record were resolved by last-write-wins (LWW):
the version with the later timestamp survives. During a billing incident, two agents
updated the same busy ticket within half a second of each other: Mumbai added "Refund
issued", Dublin added "Escalated to billing". After replication only Dublin's note
existed. Billing refunded the customer a second time, and the audit found many more
tickets with silently lost notes during busy periods.

## Root cause
LWW compares timestamps only. "Dublin read Mumbai's edit and then replaced it" and
"Dublin and Mumbai edited the same old version independently" both look like two
versions with two timestamps, and LWW throws one away in both cases. The first is a
normal update; the second is a **concurrent** edit where either answer loses data. (Clock
skew between regions makes LWW worse, see problem 022, but it would lose this note even
with perfect clocks.)

## Solution
Every version carries a **version vector**: one counter per replica, recording which
writes the version was based on.
- A client `read()`s all current values plus a *context* (the merged vector) and passes
  that context back on `write()`. The replica increments its own counter on top of it.
- `descends(newer, older)` is true when every counter in `older` is ≤ the same counter in
  `newer`, i.e. the writer had seen the older version. Such versions are replaced.
- If neither vector descends from the other, the edits were concurrent: `keep_latest()`
  keeps **both** as siblings, and every replica converges on the same pair after `sync()`.
- The next read returns both siblings; the application merges them (here: keep both
  notes) and writes the result with the merged context, which descends from both and
  replaces them everywhere.

## Trade-offs
- The application must handle siblings. For data with an obvious merge (sets of tags,
  appended notes, counters) a CRDT can merge automatically (see problem 006); for others
  you show both versions to a human.
- Vectors grow with the number of replicas that wrote the key. With a few regions this is
  tiny; systems with many writers use dotted version vectors or prune old entries.
- Clients must send back the context they read. A blind write without context becomes a
  sibling of everything instead of replacing it, which is safe but noisy.
- If concurrent edits must be prevented rather than merged, route writes for a record to
  one home region (or use a consensus-backed store) and accept the extra latency.

## Run
```bash
python -m unittest -v test_solution.py
```
