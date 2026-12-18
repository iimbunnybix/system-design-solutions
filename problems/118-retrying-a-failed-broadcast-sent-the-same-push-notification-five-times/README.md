# 118 · Retrying a failed broadcast sent the same push notification five times

## Problem
A food-delivery app sends marketing push notifications to all subscribers of a city. A
campaign is one background job: load the device tokens, loop over them, call the push
provider for each. The job queue retries a failed job up to 5 times.

During a lunch campaign the push provider had a bad day and timed out now and then. Users
at the start of the list received the same "20% off today" notification five times within
a few minutes; many turned notifications off or uninstalled the app, and app-store reviews
complained about spam. Most of the city got nothing at all. The job ended as "failed after
5 attempts", which hid how much damage it had done.

The tests use 10,000 devices and a provider that fails on every 3,000th call. Each attempt
gets 2,999 devices further, fails, and starts again from the first device. After 5 attempts
**2,999 devices have 5 copies** and **7,001 have none**.

## Root cause
The unit of retry (the whole job) was much bigger than the unit of work (one notification),
and the job kept no record of its progress. A retry could not know who already had the
message, so it sent to everyone again. Sends to a phone cannot be undone, so the repeated
work was visible to users, not just wasted.

With failures spread through the list, retrying the whole job also never finishes: every
attempt fails at about the same point.

## Solution
- **Record progress per recipient.** After each successful send the job writes
  `(campaign, recipient)` to a delivery log. A retry, or a rerun of the whole job, skips
  everything already logged.
- **Isolate failures.** A failed send is put on a "failed" list and the loop continues. Later
  attempts retry only those recipients: in the test, the 3 failures of the first pass are
  retried with exactly 3 calls.
- **Idempotency key at the provider.** The job crashes sometimes between "the provider
  accepted the send" and "we wrote the log". Each send passes `campaign:recipient` as a key,
  and the provider drops a repeated key, so that window does not cause a duplicate.
- Recipients still failing after all attempts are returned, so they can be reported or
  scheduled for later instead of making the whole campaign "failed".

Every device then receives exactly one notification. A different campaign uses a different
key, so the same device can receive it.

## Trade-offs
- The delivery log adds one write per recipient. For millions of recipients, write in
  batches and record progress after each batch; a crash then repeats at most one batch,
  which the idempotency key absorbs.
- Not every provider supports idempotency keys, and those that do keep them only for a
  limited time. Without one, the result is at-least-once delivery: rare duplicates after
  crashes remain possible, and that limit should be stated rather than hidden.
- Large campaigns are better split into many small jobs (for example 1,000 recipients each),
  so retries, parallelism and progress tracking happen at that size.
- A marketing message that arrives hours late may be worse than none ("lunch offer" at
  9 pm). Give each campaign a deadline after which retries stop.

## Run
```bash
python -m unittest -v test_solution.py
```
