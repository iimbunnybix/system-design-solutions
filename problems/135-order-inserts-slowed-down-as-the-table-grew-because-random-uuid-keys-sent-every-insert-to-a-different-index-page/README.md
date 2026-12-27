# 135 · Order inserts slowed down as the table grew, because random UUID keys sent every insert to a different index page

## Problem
A food-delivery platform moved order creation to several independent services and
switched the `orders` primary key from a database sequence to random UUIDv4, so any node
could create IDs without coordination. For the first weeks nothing changed. Then, as
the table grew past the size of the database's memory cache, order inserts got steadily
slower, disk read IOPS on the primary climbed with every million rows, and at the Friday
dinner peak checkout latency breached its SLO even though traffic was no higher than
the month before. Adding CPU did not help; the database was waiting on disk.

## Root cause
A primary key is a B-tree, and a B-tree keeps keys sorted. A random UUID belongs at a
random place in that order, so each insert must update a random leaf page. While the
whole index fits in the cache that costs nothing, but once it is larger, almost every
insert first has to read its page from disk. The simulation here (100 keys per leaf
page, a 50-page LRU cache) shows the cost of an insert rising with table size: 0 disk
reads per 1,000 inserts at 2,000 rows, 178 at 5,000, 781 at 20,000 and 951 at 80,000.
Random inserts also split pages in the middle, leaving them about two-thirds full, so
the index is roughly 50% bigger than it needs to be (300 leaf pages instead of 200 for
20,000 keys), which makes it outgrow the cache sooner.

## Solution
Use time-ordered UUIDs (UUIDv7, RFC 9562): the top 48 bits are the Unix time in
milliseconds and the remaining 74 bits are random, so IDs are still generated on any
node without coordination, but new IDs are always larger than old ones.
`Uuid7Generator` also increments the random part within one millisecond (the RFC's
"monotonic random" method), so IDs from one generator strictly increase.
- Every insert lands on the right-most leaf page, which is always in the cache: 0 disk
  reads per 1,000 inserts at every table size in the simulation.
- When that page is full a fresh page is started and the old one stays 100% full (the
  append optimisation real databases use), so 20,000 keys need exactly 200 pages.
- The tests also check the UUID layout (version 7, RFC 4122 variant, timestamp in the
  top bits) and that two nodes generate different IDs in the same millisecond.

## Trade-offs
- IDs leak creation time to anyone who sees them. If order IDs are shown to customers
  and that matters, expose a separate random public ID and keep UUIDv7 internal.
- IDs from different nodes interleave within a millisecond, and clock skew between nodes
  puts some inserts slightly out of order. That costs a little locality, nothing more;
  uniqueness never depends on the clock thanks to the random bits.
- Monotonic order across *one* node holds only if its clock never steps backwards; the
  generator then keeps counting from the last value, as here, rather than going back.
- The right-most page becomes a hot spot for concurrent inserts on one primary, and on a
  range-partitioned distributed database all new rows go to the same shard (see problem
  017). There, a hash-partitioned key or a sharded prefix is the better choice.
- Python 3.14 adds `uuid.uuid7()`; this code builds the same layout by hand so the
  tests can use a seeded generator.

## Run
```bash
python -m unittest -v test_solution.py
```
