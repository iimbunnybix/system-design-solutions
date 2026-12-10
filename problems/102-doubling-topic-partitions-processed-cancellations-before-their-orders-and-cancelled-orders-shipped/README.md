# 102 · Doubling a topic's partitions processed cancellations before their orders, and cancelled orders shipped

## Problem
An e-commerce platform publishes order events (`created`, `paid`,
`cancelled`, ...) to a Kafka-style topic, keyed by order id, so all events of
one order land in the same partition and are processed in order. During a
big sale the fulfilment consumers fell behind, so the team increased the
topic from 4 to 8 partitions and added consumers. Within the hour the
warehouse shipped orders that customers had cancelled minutes after placing
them. The order service's log showed "cancel for unknown order, ignored"
followed, seconds later, by the `created` event for the same order.
Refunds, return shipping and angry customers followed.

In the simulation (about 400 backlogged events across 4 partitions, then an
order is created, the topic grows to 8 partitions, and the order is
cancelled), the original consumers process the **cancel 4th and the create
402nd**, and the cancelled order ends up active.

## Root cause
Key-based partitioning is `hash(key) mod partition_count`. Changing the
partition count changes the result for most keys (in the tests, `order-1`
moves from partition 3 to partition 7). Records already written stay in the
old partition. So for a key that moved, its old events sit in the old,
backlogged partition while its new events go to a brand-new, empty partition
that a fresh consumer reads immediately. The per-key ordering guarantee only
holds while the mapping is fixed; the resize silently broke it for every
moved key with events in flight.

## Solution
`fenced_consume` in `solution.py` makes the resize a barrier:

1. Every record is tagged with the topic's **partitioning generation**,
   which `Topic.resize` increments.
2. Consumers process a record only if no record of an **older generation**
   is still unprocessed anywhere. Partitions that hold only new-generation
   records pause until the old backlog is drained, then everything continues
   in parallel under the new mapping.

With the fix, the moved order's events are processed `created` then
`cancelled`, the order stays cancelled, every record is still processed
exactly once, and a topic that was never resized is consumed exactly as
before.

## Trade-offs
- New-partition traffic waits for the old backlog to drain, which is the
  moment you added partitions because you were behind. The pause is the
  price of ordering; a finer version blocks only keys whose partition
  actually moved, at the cost of tracking them.
- Real brokers do not offer this barrier. Common practice: over-provision
  partitions up front so you never resize; or create a new topic with more
  partitions, pause producers, let consumers drain the old topic, then
  switch; or make consumers tolerate reordering (version numbers per order,
  buffering events that arrive for unknown orders).
- Ignoring a cancel for an unknown order made the reordering harmful.
  Parking such events and retrying them, or rejecting late `created` events
  older than a seen `cancelled`, is a cheap extra safeguard.
- Problem 039 covers a related bug: no key at all (round-robin), so events
  were never ordered in the first place.

## Run
```bash
python -m unittest -v test_solution.py
```
