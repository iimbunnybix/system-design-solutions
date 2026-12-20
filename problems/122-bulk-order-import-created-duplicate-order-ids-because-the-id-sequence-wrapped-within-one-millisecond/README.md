# 122 · Bulk order import created duplicate order ids because the id sequence wrapped within one millisecond

## Problem
An order service mints 64-bit Snowflake-style ids itself: 41 bits of milliseconds since a custom
epoch, 10 bits of worker id and a 12-bit sequence for ids minted in the same millisecond. It had
run for two years without a single collision at normal traffic of a few hundred orders per
second.

Then the team migrated 60,000 orders from an acquired shop with a bulk import script that
called `next_id()` in a tight loop. The import "succeeded", but afterwards customers opened
order pages showing someone else's items, and the order table's unique index rejected some
later writes as duplicates. Thousands of migrated orders shared an id with another migrated
order.

In the tests, a loop that asks for about 6,000 ids per millisecond produces **19,040 duplicate
ids out of 60,000** (only 40,960 distinct ids) with the original generator.

## Root cause
The sequence is 12 bits, so only 4,096 ids (sequence 0 to 4095) fit in one millisecond. The
original code incremented it with `(sequence + 1) & 0xFFF`: the 4,097th request in the same
millisecond wrapped silently to sequence 0, producing exactly the id issued at the start of that
millisecond. Normal traffic never came close to 4,096 ids per millisecond on one worker, so the
wrap had never happened; a batch job on a fast machine hit it every millisecond.

## Solution
- **Never wrap within a millisecond.** When the sequence is exhausted, `IdGenerator` waits for
  the clock to reach the next millisecond and restarts at 0. The 4,097th id gets timestamp + 1,
  sequence 0.
- The cost is bounded: 60,000 ids need ⌈60,000 / 4,096⌉ = 15 milliseconds, so the generator
  waits 14 times. Slower traffic never waits.
- **Guard against the clock going backwards**, which would reuse timestamps the same way: a
  backward step of up to 5 ms is waited out, a larger one raises `ClockMovedBackwardsError`
  instead of minting ids that may already exist (see problem 106 for the restart case).
- The clock is injected, so tests use fake clocks and never really sleep.

## Trade-offs
- Throughput per worker is capped at 4,096 ids per millisecond. A faster import needs more
  worker ids (each with its own 4,096) or a layout with more sequence bits and fewer timestamp
  or worker bits.
- Refusing on a large backward jump turns a duplicate-id bug into an availability problem for
  that worker; operators must alert on it. Persisting the last timestamp and refusing to start
  below it covers restarts, which this in-memory guard cannot.
- Waiting by spinning burns a little CPU; `SystemClock` sleeps in 0.1 ms steps, which is fine
  for a wait of at most 1 ms.
- Database sequences or UUIDv7 avoid hand-rolled bit layouts entirely, at the cost of a central
  dependency (sequences) or 128-bit keys (UUIDs).

## Run
```bash
python -m unittest -v test_solution.py
```
