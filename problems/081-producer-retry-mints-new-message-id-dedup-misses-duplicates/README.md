# 081 · Orders shipped twice after broker hiccups, although the shipping consumer deduplicates by message id

## Problem
An order service publishes an `order_placed` event to a message broker; a
shipping service consumes it and books a courier. To survive redelivery, the
consumer stores every processed `message_id` and skips repeats. During a
broker leader election (a few seconds of slow acks), about 300 orders were
shipped twice. The dedup store was healthy, and the duplicate messages had
**different** message ids, so to the consumer they looked like two
different orders being placed.

## Root cause
The producer created the id inside its send loop:
`Message(str(uuid.uuid4()), ...)` on **every attempt** (`naive_publish`).
A publish timeout does not mean the broker rejected the message. Here it had
stored it and only the ack was lost. The retry then published the same
business event under a **new id**. Consumer-side deduplication can only
remove copies that share an id, so the dedup layer was bypassed exactly when
it was needed. In the reproduction one lost ack ships `order-42` twice, and
two lost acks produce three messages with three different ids.

## Solution
- `message_id_for(order_id, event_type)` derives the id from the **business
  event**: a SHA-256 of `event_type` and `order_id` joined by a separator
  that cannot appear in either (`\x1f`), so `("a:b", "c")` and
  `("a", "b:c")` cannot collide.
- `publish` builds the message **once** and resends that exact message on
  every retry.
- Because the id depends only on the event, a re-publish after a producer
  crash (for example an outbox replay) also carries the same id and is
  deduplicated. Different events for one order (`order_placed`,
  `order_cancelled`) still get different ids.

## Trade-offs
- The id must include everything that makes an event distinct. If one
  order can legitimately produce two `order_placed` events (re-placed after
  editing), add a version or sequence number, or real events get dropped.
- Broker-side idempotent producers (for example Kafka's
  `enable.idempotence`) remove duplicates from producer retries inside one
  producer session, but not after a producer restart, and not across
  services. A business-level id covers both.
- Deduplication still needs the consumer's store to remember ids long
  enough to outlive retries and replays (see problem 069).
- A random id generated **once** when the event is created, and stored with
  it (for example in an outbox row), works as well as a hash. What breaks
  dedup is generating it per send.

## Run
```bash
python -m unittest -v test_solution.py
```
