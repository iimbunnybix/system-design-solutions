# 147 · In-app notifications went missing after every subscriber crash, because it acknowledged messages before processing them

## Problem
A marketplace publishes "your order has shipped", "new message from seller"
and similar events to a message broker. A notification subscriber reads them
and writes each one into the user's in-app inbox (the bell icon). After a
release that made the subscriber run out of memory now and then, support got
tickets from buyers who never saw that an order had shipped, and sellers who
missed buyer messages and got bad reviews for slow replies. The broker's dashboards showed no backlog and no dead letters, and
the subscriber logs showed no errors for the missing notifications: they had
simply never been processed.

In the tests 1,000 notifications are published and the subscriber reads them
in batches of 50. It crashes once, 20 messages into its 8th batch. With the
original code **30 notifications are lost** (970 reach the inbox) and the
broker redelivers **0**.

## Root cause
The subscriber acknowledged each batch as soon as it received it and only
then wrote the notifications (`naive_handle_batch`). An ack tells the broker
"this message is done, delete it". At that moment the messages existed only
in the subscriber's memory. When the process died, the remaining 30 of the
batch were in no queue, no inbox and no log. The broker was working as
designed: at-least-once delivery only protects messages that have not been
acknowledged yet. Acking on receipt turned it into at-most-once delivery.

## Solution
- **Ack after the durable write** (`handle_batch`): a message is
  acknowledged only after its notification has been written to the inbox.
  Until then it stays in flight at the broker.
- **Crash means redelivery, not loss**: when the subscriber's connection
  drops, the broker puts every unacknowledged message back at the front of
  the queue (`subscriber_disconnected`). The same crash now ends with all
  **1,000** notifications in the inbox; **31** messages were redelivered.
- **Idempotent handler** (`Inbox.write`): the crash can also hit between
  the write and the ack, as it does in the test. That one message is then
  delivered and written twice (1,001 write attempts), but the inbox upserts
  by notification id, so users still see exactly 1,000 notifications.

## Trade-offs
- Delivery becomes at-least-once, so every handler with a side effect must
  be idempotent. An upsert by id works for a database row; an external call
  (push, email, SMS) needs a provider idempotency key or a "sent" record
  checked first, and a crash between the call and the record can still
  send twice.
- Acking one message at a time costs a broker round trip each; batch acks
  after the whole batch is written are cheaper but redeliver more after a
  crash.
- Messages in flight block redelivery until the broker notices the
  disconnect or an ack deadline passes; a handler slower than that deadline
  gets duplicates (problem 025).
- A message that crashes the handler every time ("poison message") is now
  redelivered forever. Count deliveries and move it to a dead-letter queue
  after a few attempts.

## Run
```bash
python -m unittest -v test_solution.py
```
