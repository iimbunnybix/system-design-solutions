# 107 · Order consumer down over a long weekend silently skipped four days of orders after restart

## Problem
A marketplace publishes every paid order to an `orders` topic in a
Kafka-style log with **72-hour retention**. The fulfilment consumer reads the
topic and creates warehouse pick lists. On a Friday evening before a holiday
weekend the consumer crashed on a bad deploy; its pod stayed in
`CrashLoopBackOff` and nobody was paged because the service had no traffic of
its own to alert on. On Tuesday, 96 hours later, an engineer fixed the deploy
and the consumer started cleanly, showing zero lag.

Customers who had ordered over the weekend never received anything. The
consumer had not processed a single weekend order: four days of orders were
invisible to the warehouse until support tickets piled up.

In the simulation (60 orders an hour, a 96-hour outage) the original consumer
processes **0** orders on restart: **1,440** had been deleted by retention and
**4,320** that were still in the log were skipped.

## Root cause
Two failures stacked:

1. **Retention deleted data that had not been read.** Retention is time
   based and knows nothing about consumers. After 72 hours the messages at
   the consumer's committed offset were gone, so the broker answered
   *offset out of range*.
2. **The reset policy was `latest`.** On an out-of-range offset the client
   jumped to the end of the log. That discarded the 72 hours that were
   still retained, and did it silently: starting at the end looks exactly
   like a healthy, caught-up consumer.

## Solution
- **`safe_resume` resets to the earliest retained offset** (`earliest`
  policy) and processes everything still in the log: **4,320** orders.
- **The gap is reported, never swallowed**: the 1,440 deleted offsets are
  returned with a `DATA LOSS` alert naming the range, so the orders can be
  replayed from the source of truth (the orders database or an outbox).
- **Lag-age alerting** pages when the oldest unread message is half-way to
  being deleted (36 hours of 72). In this outage it fires **36 hours** in,
  leaving 36 hours to fix the consumer before any data is lost. An outage
  shorter than retention (48 hours here) loses nothing and resumes cleanly.

## Trade-offs
- `earliest` can replay a lot of data at once after a long outage; the
  consumer must be idempotent (system-design problem 069) and able to catch
  up faster than producers write.
- Lag in *messages* is a poor alert: it scales with traffic. Lag in *time*
  (age of the oldest unread message) compared with retention is what predicts
  data loss.
- For topics that are the system of record, retention by time is the wrong
  tool: use longer retention, tiered storage, or compaction, and keep the
  database as the replay source.

## Run
```bash
python -m unittest -v test_solution.py
```
