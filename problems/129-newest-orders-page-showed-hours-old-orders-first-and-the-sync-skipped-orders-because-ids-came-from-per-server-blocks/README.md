# 129 · Newest-orders page showed hours-old orders first and the partner sync skipped orders, because ids came from per-server blocks

## Problem
A food-delivery marketplace runs its order API on several app servers. To avoid a
database round trip for every new order id, each server reserves a **block of 1,000 ids**
from a central allocator (the hi/lo pattern) and hands them out locally. Ids are unique
and creating orders got faster.

Two things broke. The restaurant dashboard's "latest orders" list, sorted by id
descending, showed orders from hours ago above orders placed a minute ago, so kitchens
started cooking stale tickets first. Worse, the courier partner's sync asked for "orders
with id greater than the last id I saw" every few minutes. Once it had seen an id from a
server holding a higher block, every new order from servers with lower blocks had a
smaller id and was **never delivered**: those orders were paid for but no courier came.

In the simulation two servers create six orders. The naive "latest" page lists orders
created at seconds 400, 100 and 500, in that order, and the partner sync never receives
orders 3 and 4.

## Root cause
Block allocation makes ids **unique, not ordered**. `app-1` hands out 1, 2, 3, ... while
`app-2` hands out 1001, 1002, ... at the same time, so order 1001 (created at second 100)
sorts above order 4 (created at second 500). Sorting by id, or using "last id seen" as a
cursor, silently assumed that a bigger id means a newer order.

## Solution
Order and paginate by the composite key **(created_at, id)**:

- `latest` sorts by `(created_at, id)` descending and pages with "strictly before the last
  key of the previous page", so paging returns every order exactly once.
- `sync_since` returns orders with a key **after** the cursor, oldest first, and the
  partner stores the last key it received (`cursor_after`) instead of the last id.
- The id is only a tie-breaker for orders created in the same second.
- Ids are not ordered even within one second, and an order becomes visible only when its
  transaction commits, a moment after `created_at`. So the sync never hands out orders
  younger than `SETTLE_SECONDS` (5 s): by then every order of that second is visible, and
  the cursor cannot move past one that has not appeared yet.

In the tests the latest page shows seconds 500, 400, 300, the sync delivers all six orders
once, and an order with a smaller id that commits late in the same second is not skipped.

## Trade-offs
- `created_at` must come from one clock (the database's), not each app server's, or
  clock skew brings back the same misordering.
- The settle delay must be longer than the longest transaction; a transaction that stays
  open longer than that can still be skipped. A change log (CDC / outbox with a
  database-assigned sequence on commit) is the fully safe cursor.
- The query needs an index on `(created_at, id)`.
- Alternative: ids that embed time (Snowflake-style or UUIDv7) keep ids roughly time
  ordered, but servers' clocks still differ slightly, so the settle delay is still needed
  for a sync cursor.

## Run
```bash
python -m unittest -v test_solution.py
```
