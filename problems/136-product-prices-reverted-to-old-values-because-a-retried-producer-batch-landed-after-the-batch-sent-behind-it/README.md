# 136 · Product prices reverted to old values, because a retried producer batch landed after the batch sent behind it

## Problem
A home-appliance retailer reprices thousands of products every morning. The pricing
service publishes each change to a partitioned log, keyed by product ID so that all
changes to one product stay in one partition, and the catalogue service applies them in
log order. To keep up with the morning burst the producer was tuned to keep several
batches in flight at once with retries enabled. After a network blip during repricing,
about 2% of products showed the previous day's price on the website for hours. Some
items sold below cost, and the pricing team found that re-running the job "fixed" it
until the next blip.

## Root cause
Keying by product guarantees order only for messages the log writes in the order they
were sent. With several batches in flight, batch 0 timed out on the network, batches 1
and 2 (sent right behind it) were written, and then the retry of batch 0 was written
last. The partition now held `[1, 2, 0]`, so consumers applied the older prices of
batch 0 after the newer ones: in the reproduction the kettle ends at 29.99 instead of
24.99 and the toaster at 49.99 instead of 39.99. A second failure mode comes from the
same retries: when the broker writes a batch but its reply is lost, the retry writes it
again (`[0, 1, 2, 1]`).

## Solution
Use the idempotent-producer protocol (as in Kafka with `enable.idempotence=true`):
- the producer numbers its batches per partition (`Batch.sequence`);
- `SequencedBroker` appends a batch only if it carries the next expected number;
- a batch that arrives early (an earlier one is missing) is rejected as
  `OUT_OF_ORDER` and the producer resends it after the missing one;
- a retry of a batch that is already written is answered `DUPLICATE`, which counts as
  success, so a lost reply no longer causes a second write.

With the same failures the log is `[0, 1, 2]` and consumers end with the latest prices.
A test with several lost requests and a lost reply in different rounds still ends in
order, and a batch that can never be delivered raises instead of being skipped.

## Trade-offs
- Rejecting early batches costs a resend of everything behind a failed batch, so a
  flaky network reduces throughput. Kafka limits this by allowing at most 5 in-flight
  requests per connection when idempotence is on.
- Sequence numbers are per producer instance. A producer that restarts gets a new
  identity, so ordering between its old and new batches is not protected; for that you
  need transactional producers or a version number in each message that consumers check
  ("ignore a price older than the one I have").
- The simple alternative is one request in flight (`max.in.flight.requests.per.connection=1`),
  which preserves order without broker support at a large cost in throughput.
- Ordering in the log is not the end of the story: a consumer that processes messages of
  one key in parallel can reorder them again (see problem 087).

## Run
```bash
python -m unittest -v test_solution.py
```
