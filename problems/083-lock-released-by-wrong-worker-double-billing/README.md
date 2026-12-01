# 083 · Customers were billed twice after a GC pause let two workers run the nightly invoice job

## Problem
A billing service runs its nightly invoice job on a pool of workers. Only one
worker may run it, so each worker first takes a Redis-style lock: `SET
lock:nightly-invoices locked NX` with a 30 s TTL (so a crashed worker
cannot block the night forever), and `DEL` it when
done. One night worker A hit a 40 s stop-the-world GC pause. Its lock
expired, worker B took it and started invoicing. A woke up, finished its
batch and released the lock, and seconds later worker C acquired it too. B
and C invoiced the same customers in parallel, and thousands of customers
were charged twice, followed by refunds, support tickets and chargeback fees.

## Root cause
The release did not check **who** owned the lock. Every holder stored the
same value, and `release()` was an unconditional `DELETE`, so A deleted the
key that now belonged to B. In the reproduction (`simulate_invoice_night`,
fake clock, 30 s TTL):
- t=0 A acquires; A then pauses for 40 s, and the key expires at t=30;
- t=31 B acquires and starts the job;
- t=40 A wakes and calls `release()`, which deletes **B's** key;
- t=41 C acquires a lock that should still be held by B.

The naive run lets `["A", "B", "C"]` all run the job.

## Solution
`OwnedLock` makes the lock value identify its holder:
1. `acquire()` generates a fresh random 128-bit owner token (seeded in
   tests) and stores it with `SET NX` plus TTL;
2. `release()` is an atomic **compare-and-delete**: the store deletes the key
   only if its value still equals the caller's token. `extend()` is the same
   check before resetting the TTL, so a stale worker cannot keep someone
   else's lock alive;
3. both checks run inside `SharedStore` under its mutex, the way a Redis Lua
   script (`if GET == token then DEL`) runs without other commands
   interleaving. Doing `GET` and then `DEL` from the client would reopen the
   race: the key could expire and change owner between the two calls.

In the same scenario A's `release()` returns `False`, B's lock survives and C
is turned away, so only `["A", "B"]` ran.

## Trade-offs
- This stops a stale worker from *releasing or extending* a lock it lost; it
  does **not** stop that stale worker from continuing its work. A and B
  still overlapped from t=31 to t=40 above. Protecting the resource from the
  paused writer itself needs fencing tokens checked by the resource (see
  problem 004, lease-fencing-tokens), or making the job idempotent (an
  invoice per customer per period keyed by a unique constraint), which is
  the real backstop against double billing.
- A false return from `release()`/`extend()` is a signal that work may have
  overlapped; log and alert on it instead of ignoring it.
- TTL choice remains a trade-off: short TTLs recover quickly from crashes
  but expire during pauses; long TTLs block the job longer after a crash.
- A single Redis node is a single point of failure, and asynchronous
  replication can lose a lock on failover. Consensus-backed locks (etcd,
  ZooKeeper) are stronger when correctness matters more than latency.

## Run
```bash
python -m unittest -v test_solution.py
```
