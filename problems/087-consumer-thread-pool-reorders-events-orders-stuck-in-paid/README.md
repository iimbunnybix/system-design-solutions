# 087 · Gift cards that had already been delivered showed "paid, awaiting delivery" after the consumer was made multi-threaded

## Problem
A gift-card shop publishes order events (`created`, `paid`, `shipped`) to a
log topic, partitioned by order id, so each order's events are stored in
order (problem 039 fixed the producer side). An order-status service
consumes the partition and writes each order's latest status to a table
that the website and support tools read.

To keep up with holiday traffic, a developer replaced the single consumer
loop with an 8-thread pool: the loop reads messages in order and hands each
one to the next free thread. Throughput was fine, but support was flooded
with customers whose gift card had arrived by email while their order page
said "paid, awaiting delivery". Nothing was lost; the statuses were simply
written in the wrong order.

In the simulation (2,000 orders, events of an order arriving up to 10 ms
apart, `paid` handlers taking 2-30 ms because they call a fraud API,
`shipped` handlers 1-10 ms), the thread pool leaves **1,359 of 2,000
orders (68%)** stuck at `paid`.

## Root cause
The log guarantees order **within a partition**, but only for a consumer that
processes the partition sequentially. Handing consecutive messages to
different threads starts them in order but lets them **finish** in any order.
A slow `paid` handler that started first finishes after the quick `shipped`
handler of the same order, and since the status table is last-write-wins,
the older status overwrites the newer one.

## Solution
`keyed_lane_schedule` in `solution.py` keeps eight parallel workers but
assigns work by key instead of by availability:

1. Each message goes to lane `crc32(order_id) % 8`. `crc32` is stable across
   processes and restarts, unlike Python's salted `hash()`.
2. A lane processes its messages one at a time, in log order, so all events
   of one order run sequentially.
3. Different orders still land on different lanes and run in parallel.

With lanes, **0** orders end up with a stale status, `per_key_order_preserved`
holds, and the whole stream finishes at 10,033 ms against 10,030 ms for the
unordered pool, so almost no throughput is lost at this load.
`naive_pool_schedule` keeps the original behaviour for comparison.

## Trade-offs
- A hot key (one order with many events, or a skewed key like a merchant id)
  serialises its lane and delays the other keys hashed there. Choose the
  finest key that needs ordering, and watch per-lane queue depth.
- Offsets can only be committed up to the lowest offset not yet finished
  across all lanes, otherwise a crash skips messages. Track completed
  offsets and commit the contiguous prefix.
- Version checks in the database (write only if `event_sequence` is newer,
  as in problem 008 of data-ml-engineering-solutions) protect against
  reordering from any source and are worth adding as well; lanes alone do
  not help if two consumers ever process the same partition.
- More partitions (and consumers) are the other way to scale, but
  partitions are costly to add later (problem 047) and change key placement.

## Run
```bash
python -m unittest -v test_solution.py
```
