# 103 · Couriers were dispatched to cancelled orders because the status index lagged behind

## Problem
A food delivery platform stores orders in a key-value database (a
DynamoDB-style table keyed by order id). The dispatch service runs every few
seconds per city and asks a **global secondary index** on `status` for orders
that are `READY` for pickup, then assigns couriers. On busy evenings
restaurants and couriers reported two problems: couriers arriving for orders
the customer had cancelled a moment earlier, and two couriers turning up for
the same order. Worse, a cancelled order sometimes flipped back to
`ASSIGNED`, so the refund flow skipped it and the customer was charged.
The incidents clustered when write volume was highest.

The tests reproduce all three: a just-cancelled order receives a courier
and is overwritten as `ASSIGNED`, and two dispatch runs both assign the same
order.

## Root cause
Global secondary indexes in most distributed databases (DynamoDB GSIs,
Cassandra materialised views, search indexes fed by CDC) are updated
**asynchronously** from the base table. Reads from them are eventually
consistent and cannot be made strongly consistent. Under load the index lags
the table, so a query can return rows whose current status no longer matches
the query, and can miss rows that recently started matching.

The dispatcher treated the index as the truth: it acted on every listed
order and wrote `ASSIGNED` unconditionally, overwriting whatever the order's
real status was, including `CANCELLED` or an assignment made by a parallel
dispatcher.

## Solution
`solution.py`:
1. **Index results are candidates.** `still_ready_orders` re-reads each
   candidate from the primary table with a strongly consistent read and keeps
   only those still `READY`.
2. **Conditional writes.** `OrderStore.assign_if_ready` only changes an
   order that is still `READY` (a condition expression / compare-and-set in a
   real database). The re-check can still race with a cancel or another
   dispatcher; the condition is what makes the assignment correct.
3. `dispatch` assigns couriers only for successful conditional writes, so a
   courier is never consumed by an order someone else already took.

## Trade-offs
- The re-read costs one primary read per candidate (batch it); far cheaper
  than a wasted courier trip.
- The lagging index can also **miss** new `READY` orders for a moment. That
  is acceptable here because dispatch runs again in a few seconds; if missing
  rows matters, query the primary table by key or use a strongly consistent
  local index on the same partition.
- Conditional writes turn races into failures the caller must handle
  (skip and move on here). Under heavy contention many dispatchers repeatedly
  losing the same rows suggests partitioning work, for example one
  dispatcher per city.

## Run
```bash
python -m unittest -v test_solution.py
```
