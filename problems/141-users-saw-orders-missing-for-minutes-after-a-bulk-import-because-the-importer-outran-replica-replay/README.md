# 141 · Customers' new orders "disappeared" for minutes during a bulk catalog import, because the importer wrote faster than the replicas could replay

## Problem
An online shop writes to one primary database and serves most reads,
including "my orders" and order status pages, from read replicas. The read
path assumes replicas are at most about a second behind; read-your-writes
is handled by sending a user's reads to the primary for one second after
they write.

Every month a catalog import loads about a million product rows. It used
to run at night; when it was moved to the afternoon, support was flooded
with "I placed an order and it's not in my account" and "payment taken but
order missing" tickets. Several customers ordered again, and were charged
twice. The primary was healthy throughout and the import finished quickly.

The tests model it: replicas replay 5,000 rows a second, customers write
1,000 rows a second, and the importer writes 20,000 rows a second. The
import finishes in **50 seconds**, but replica lag grows every second of it,
reaching **161 seconds**. After the import, with live traffic continuing,
the replica still needs about 200 more seconds to catch up (800,000 rows of
backlog drained at 4,000 rows a second).

## Root cause
The primary can accept writes in parallel, but a replica replays the
replication stream far more slowly (often a single apply thread). Any
sustained write rate above the replica's replay rate builds a backlog, and
lag is backlog divided by replay speed. Nothing connected the importer's
speed to the replicas: it was throttled only by what the primary would
accept. Once lag passed the read path's one-second assumption, any order
written more than a second ago and read from a replica could be missing.

## Solution
`lag_aware_batches` makes the importer check replica lag **before every
batch** and send a batch only if the replica would stay within the
1-second target afterwards; otherwise it waits for the next second. Live
traffic is written first and is never throttled, so the import uses only
the replay capacity left over:
- with steady traffic, lag never exceeds **1.0 s** and the import takes
  **250 seconds** (5,000 - 1,000 = 4,000 rows a second for the import);
- when live traffic triples after a minute, the importer slows down by
  itself and finishes in **440 seconds**, still never over the target;
- if live traffic alone exceeds what the replica can replay, the import
  never makes progress and `run_import` raises instead of running forever.

## Trade-offs
- The import is five times slower. That is the real cost of not breaking
  reads; run it at night if it must be fast, or load into a staging table
  and swap.
- Real lag measurements arrive late (heartbeat tables, `pg_stat_replication`
  or `Seconds_Behind_Master` sampled every few seconds), so a real importer
  needs a lower target than the read path tolerates and small batches, or
  it overshoots. Tools such as gh-ost and pt-online-schema-change throttle
  on replica lag the same way.
- With several replicas, throttle on the slowest one that serves reads, or
  take a lagging replica out of the read pool.
- Lag-aware reads are a complementary fix: route a read to the primary (or
  wait) when the replica's position is behind the user's last write, which
  protects users even when something else causes lag.

## Run
```bash
python -m unittest -v test_solution.py
```
