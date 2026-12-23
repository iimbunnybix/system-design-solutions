# 128 · Cancelled orders were shipped because a failed update went to the retry topic and was applied after the cancellation

## Problem
An online pharmacy's order service consumes an `order-events` topic, partitioned by order
id so each order's events arrive in order, and writes each order's current status to the
database the warehouse reads. To stop one slow database call from blocking a partition,
the team added a common pattern: an event that fails with a timeout is published to an
`order-events-retry` topic and the consumer moves on.

During a database failover a few dozen customers cancelled within minutes of paying.
Their cancellations were applied, then the retry consumer applied their older `PAID`
events on top. The warehouse saw "paid", picked and shipped the orders, and the pharmacy
paid for return couriers and refunds and had to explain why cancelled prescriptions arrived.

## Root cause
Partitioning by order id only guarantees order **within the partition**. Moving a failed
event to a separate retry topic takes it out of that sequence: the order's next event
(`CANCELLED`) is applied immediately, and the retried `PAID` is applied later, so the
last write wins with the **older** state. In the tests order 42's events are applied as
1, 3, 2 and the order ends up `PAID`.

## Solution
`KeyOrderedConsumer` keeps the order **per key**:

- When an event fails with a transient error, it is **parked** under its order id.
- Every later event for an order that has parked events is parked **behind** them instead
  of being applied, so nothing jumps the queue.
- `retry_parked` replays each order's parked events strictly in sequence and stops at the
  first one that fails again; the order stays blocked until it succeeds.
- Other orders keep flowing, so one slow order does not block the partition.
- `blocked_orders` exposes the waiting orders for a metric and an alert.

In the tests the events are applied as 1, 2, 3, order 42 stays `CANCELLED`, and order 7
is processed without waiting.

## Trade-offs
- Parked events live in the consumer's memory here; in production the parking lot must be
  durable (a table or a compacted topic keyed by order id), and the consumer must not
  commit offsets past events that exist only in memory.
- An order whose event never succeeds blocks all its later events. After a limit it should
  go to a dead-letter queue with an alert, and its later events with it.
- A simpler guard is to make updates conditional on a version (`UPDATE ... WHERE
  sequence < :new`), so stale events are ignored. That stops the wrong final state, but the
  stale event is dropped rather than applied in order, which is not right for every event
  type (for example, events that add line items).

## Run
```bash
python -m unittest -v test_solution.py
```
