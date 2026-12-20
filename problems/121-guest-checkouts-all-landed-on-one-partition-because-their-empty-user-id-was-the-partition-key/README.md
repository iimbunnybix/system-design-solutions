# 121 · Guest checkouts all landed on one partition because their empty user id was the partition key

## Problem
An online shop publishes every checkout step (order created, paid, confirmed) to a 12-partition
event log; one consumer per partition updates stock and sends confirmation emails. Events are
keyed by user id so that one customer's events are always processed in order.

A flash sale was promoted to new customers, most of whom checked out as guests. Within minutes
one partition's consumer lag started climbing while the other eleven consumers sat almost idle.
Confirmation emails arrived hours late, customers who saw no confirmation ordered again, and
support was flooded with "did my order go through?" tickets.

In the tests' seeded sale (40,000 orders, 3 events each, 60% guests), the original producer sends
**76,308 of 120,000 events (63.6%) to a single partition**. At 10 events per second per consumer,
that partition needs **about 2.1 hours** to drain, while each other partition holds about 4,000
events.

## Root cause
Guest events have no user id, and the producer substituted an empty string. Hashing is
deterministic, so every guest event got the *same* key and therefore the same partition. A key
that should identify one customer instead identified "all guests", the biggest single group of
buyers. Adding partitions or consumers does not help: one key can only ever live on one partition.

## Solution
- **Key by what actually needs ordering.** Ordering matters per order. Logged-in users keep the
  user id (all of a user's orders stay together); guests fall back to the **order id**, which
  still keeps each order's created → paid → confirmed sequence on one partition.
- **Events with no usable key are spread round-robin**, since nothing depends on their order.
- **Empty strings count as missing**, so "" can never become a key again.
- **A hot-key alarm** (`find_hot_keys`) flags any key carrying more than 20% of a window of at
  least 100 events. On the sale traffic it flags the empty key at **60.1%** of events; with the
  fixed keys nothing is flagged.

With the fix the busiest partition gets **10,335 events (8.6%; an even split is 8.3%)** and the
whole sale drains in **about 17 minutes**.

## Trade-offs
- A guest who places two orders gets them on different partitions, so the two orders are not
  ordered relative to each other. That is fine here; if cross-order ordering mattered, a stable
  guest session or device id would be the fallback instead.
- Round-robin for keyless events gives up any ordering for them. If a "keyless" event type later
  needs ordering, it must be given a real key first.
- The alarm needs a sensible threshold: a genuinely huge tenant (a marketplace's biggest seller)
  can legitimately exceed it. Such keys need their own handling, such as sub-keys (`seller:7#3`)
  with ordering restored downstream, or a dedicated topic.
- `stable_partition` uses CRC32 so all producers agree; Python's built-in `hash()` is salted per
  process and would route the same key differently in each producer.

## Run
```bash
python -m unittest -v test_solution.py
```
