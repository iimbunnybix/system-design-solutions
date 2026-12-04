# 089 · Search results stopped updating for every order after one checkout failed, and the indexer's memory kept climbing

## Problem
The orders service writes every change to an outbox table whose primary key
comes from a database sequence, and a change feed carries those rows to the
search indexer. Transactions commit slightly out of order, so the indexer
keeps a reorder buffer and applies changes strictly by sequence number:
an order's "cancelled" change must never be applied before its "created"
change.

One morning a checkout transaction took sequence number 63, then hit a
payment error and rolled back. From then on no order change reached search:
customers saw stale statuses and new orders were missing from the support
team's search. The indexer's memory grew until it was OOM-killed, restarted,
and stalled again at the same number.

In the simulation (10,000 transactions at 100 commits per second, 1% rolled
back, commit jitter of up to 20 ms, seed 42), 104 numbers are never
published. The original consumer delivers **62** changes and then holds the
other **9,834** in memory, waiting forever.

## Root cause
A database sequence hands out numbers when a transaction *asks* for one,
not when it commits. Numbers are never given back on rollback (PostgreSQL
and MySQL auto-increment both behave this way), so **gaps are normal**.
`NaiveReorderBuffer` assumes the sequence is dense: it treats "number 63 has
not arrived yet" as "63 is still coming" and has no way to decide it never
will. One rolled-back transaction blocks every later change.

## Solution
`GapTolerantReorderBuffer` keeps strict ordering for numbers that do arrive,
but gives every gap a deadline measured on an injected clock:

1. Events are delivered in order while the next number is present.
2. When the next number is missing, it is overdue since the **oldest
   buffered event** arrived (a higher number cannot commit before it unless
   it is late or gone). After `gap_timeout` (5 s here, far longer than the
   20 ms reordering window) the number is recorded in `skipped` and the
   consumer moves on. Measuring from the oldest waiting event, rather than
   from when the gap reached the head, means several gaps in a row are
   skipped together instead of each waiting a full timeout, which would let
   the consumer fall further and further behind.
3. `poll()` is meant to be called on a timer as well, so a gap is skipped
   even when traffic stops.
4. The buffer is bounded: at `max_buffered` events the gap is skipped at
   once (`reason="buffer_full"`), so memory cannot grow without limit.
5. If a skipped number arrives after all (a very slow transaction), it goes
   to `late_events` for a repair path such as re-reading that order from the
   database, instead of being dropped or applied out of order. Redeliveries
   of numbers already applied are counted and ignored.

In the simulation the fixed consumer delivers all **9,896** committed
changes in order, skips exactly the **104** rolled-back numbers, and its
buffer peaks at **500** events (5 s × 100 changes/s). With
`max_buffered=100` it never holds 100 events.

## Trade-offs
- A transaction that commits more than `gap_timeout` after a later one is
  applied out of order or not at all; it only lands in `late_events`. The
  repair path must exist and be monitored, and the timeout must be longer
  than your longest normal transaction.
- Every gap delays the changes behind it by up to `gap_timeout`. Shorter
  timeouts mean fresher search results but more false skips.
- Ordering often only matters per entity. Ordering per order id (a reorder
  buffer keyed by entity, or per-key versions applied with "newer wins")
  removes the global head-of-line blocking entirely.
- Log-based CDC (reading the database's write-ahead log, as Debezium does)
  emits changes in commit order and never sees rolled-back transactions,
  so it avoids this class of gap altogether at the cost of more
  infrastructure.

## Run
```bash
python -m unittest -v test_solution.py
```
