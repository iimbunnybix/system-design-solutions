# 101 · Stock updates were silently dropped for hours after the inventory service restarted

## Problem
A marketplace's order service keeps a local copy of stock levels, fed by
events from several inventory service instances over a message queue. The
queue delivers at least once, so the consumer deduplicated: each event
carries the producer's id and a sequence number, and the consumer dropped
any event whose sequence was not above the highest it had seen from that
producer. After a routine deploy restarted `inventory-eu-1`, stock levels
for the EU warehouse froze. Sold-out items stayed buyable (orders had to be
cancelled later) and restocked items showed as unavailable. There were no
errors anywhere: the consumer logged every event as "duplicate, skipped".
It recovered by itself hours later, without anyone understanding why.

In the simulation, a producer sends 500 events, restarts and sends 300
more: the original consumer **drops all 300**, and would only accept a new
event once the new process reached sequence 501.

## Root cause
The sequence counter lived in the producer's memory. A restart reset it to
1, but the consumer still remembered 500 as that producer's highest
sequence. To the consumer, every event from the new process looked like an
old message being redelivered. "Producer id + sequence" only identifies a
message if the sequence never goes backwards, and nothing guaranteed that
across restarts.

## Solution
Add a **producer epoch** (the same idea as the producer id + epoch in
Kafka's idempotent producer):

1. On start-up, a producer takes the next epoch for its id from
   `EpochRegistry`, a durable counter that only increases. Its sequence
   starts at 1 within that epoch.
2. `DedupConsumer` stores `(epoch, highest sequence)` per producer:
   - **higher epoch**: a restarted producer; reset the sequence and accept,
   - **same epoch**: accept only sequences above the highest (real
     duplicates are still dropped),
   - **lower epoch**: a zombie, an old instance that has not noticed it was
     replaced; reject it so it cannot overwrite newer stock levels.
3. A jump in sequence within an epoch is counted as a gap, so lost messages
   can be alerted on instead of passing silently.

With the fix all 800 events are applied, redeliveries are still dropped and
a late event from the old process is rejected.

## Trade-offs
- The epoch registry must be durable and strictly increasing; if it is
  reset, the bug returns. A database sequence or a coordination service
  (etcd, ZooKeeper) is typical.
- Persisting the producer's sequence number instead (to disk, after each
  send) also works, but adds a write per message and still breaks if the
  disk is lost or the instance is rebuilt.
- Dedup state per producer grows with every producer id ever seen; expire
  ids that have been silent longer than the queue's retention.
- This removes duplicates from producer retries and redelivery. Making the
  event handlers idempotent (set stock to a value with a version, rather
  than "subtract 1") is a second line of defence.

## Run
```bash
python -m unittest -v test_solution.py
```
