# 110 · Coordination service overloaded every night because each lock release woke all 500 waiting workers

## Problem
A nightly reconciliation job runs on 500 workers. Each worker must hold a
cluster-wide lock while it updates the shared ledger summary, so they queue
for the lock in a ZooKeeper-style coordination service: every worker
creates a sequential node (`lock-0000000000`, `lock-0000000001`, ...) and
the lowest node holds the lock.

As the fleet grew, the coordination service's CPU and network spiked every
night at job start. Other systems that used the same ensemble for service
discovery and leader election saw slow responses and expired sessions. In
the test replay, one round of 500 workers each taking the lock once causes
**124,750 watch notifications and 125,250 reads of the lock list**, for
only 500 lock hand-overs.

## Root cause
Every waiter set a watch on the **whole list** of lock nodes. A release
changes the list, so it woke every remaining waiter; each one re-read the
list, saw it still was not first, and set the watch again. With N waiters
that is N-1 notifications for the first release, N-2 for the next, and so
on: about N²/2 in total. This is the classic "herd effect". The lock was
still correct (it was granted in order, one holder at a time); it was the
cost that grew quadratically.

## Solution
`PredecessorWatchLockClient` uses the standard ZooKeeper lock recipe:
- Each waiter watches only the node **immediately ahead of its own**
  (`watch_node`), so a release wakes exactly one client. The same round
  needs **499 notifications and 999 list reads**: one read per worker when
  it joins and one when it is woken.
- When woken, the waiter does not assume it holds the lock: it re-reads
  the list. If its predecessor left because that worker's session expired
  while waiting (not because the holder released), the waiter is still not
  first, so it watches the new node ahead of it.
- If the predecessor vanishes between reading the list and setting the
  watch (`watch_node` returns False), the waiter checks again at once
  instead of waiting for a deletion that already happened.
- Watches are one-shot, as in ZooKeeper, and a stale notification for a
  client that already holds or gave up the lock is ignored.

## Trade-offs
- The lock is still a single queue: hand-over latency is one notification
  plus one read per worker, so 500 workers still take the lock one after
  another. If the critical section is the bottleneck, shard the work (one
  lock per ledger partition) instead.
- A crashed holder blocks everyone until its session times out. A shorter
  session timeout frees the lock sooner but risks expiring healthy clients
  during GC pauses; pair the lock with fencing tokens (see problem 004).
- For "any one of N may run" jobs, leader election or a lease on a single
  key is simpler than a fair queue; the predecessor-watch trick applies
  there too to avoid waking every candidate.

## Run
```bash
python -m unittest -v test_solution.py
```
