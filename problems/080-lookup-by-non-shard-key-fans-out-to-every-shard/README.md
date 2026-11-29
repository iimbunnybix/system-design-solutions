# 080 · Login got slower every time the user database was re-sharded: each lookup by email queried all 64 shards

## Problem
A consumer app shards its `users` table by `user_id`. That works well for
profile and feed reads, which know the id. Login, password reset and
"invite by email" only know the **email**. Those paths sent the query to
every shard in parallel and took the one that answered. After the cluster
grew from 8 to 64 shards, login p75 jumped from single-digit milliseconds
to 200 ms. During a marketing push, the per-shard CPU spent on email
lookups grew with total login traffic on every shard, so adding shards
did not add login capacity.

## Root cause
A query on a key the data isn't partitioned by can't be routed, so it fans
out to **all** shards and finishes when the **slowest** one answers. If each
shard call is slow 1% of the time, a 64-way fan-out is slow with
probability 1 − 0.99⁶⁴ ≈ 47%. In the reproduction (5,000 logins, 64
shards, 5 ms normal / 200 ms slow), **48.3%** of logins take 200 ms, the
p75 is 200 ms, and the logins cost **320,000** shard calls. Each extra
shard makes it worse.

## Solution
Add a **global secondary index**, `email → user_id`, stored in its own
table and sharded by `hash(lower(email))`:
- A lookup is two point reads: one index shard, then the user's shard.
  It costs **10,000** calls for 5,000 logins (2 each). The p75 and p95 are
  both 10 ms, and only **2.1%** of logins see a slow call (the theoretical
  value is 1 − 0.99² ≈ 2%).
- `add_user` writes the user row first, then the index entry. A crash in
  between leaves an index entry missing, which a backfill can repair. It
  never leaves an entry pointing at nothing.
- Reads **verify** the email on the user row. A stale index entry (for
  example, after an email change) returns "not found", never the wrong
  account.
- Shard placement uses SHA-256, not Python's per-process salted `hash()`.

## Trade-offs
- The index is updated separately from the row, so it is eventually
  consistent. A user who just changed their email may briefly be unable
  to log in with the new one. Write both in one transaction if they share
  a database, or use an outbox/CDC pipeline to update the index.
- Uniqueness of email across shards needs the index shard to enforce it
  (a unique insert on the index row before creating the user). See
  problem 021 for that pattern.
- Alternatives: choose a shard key derived from the email (only if email
  is the main access path), or keep a replicated read-only lookup in a
  cache. Hedged requests (problem 024) cut fan-out tail latency, but not
  the load on every shard.

## Run
```bash
python -m unittest -v test_solution.py
```
