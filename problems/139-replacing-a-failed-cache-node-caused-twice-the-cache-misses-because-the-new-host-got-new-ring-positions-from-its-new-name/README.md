# 139 · Replacing one failed cache node caused twice the cache misses, because the new host got new ring positions from its new name

## Problem
A product-catalog cache runs on 10 nodes behind a consistent-hash ring (100 virtual
nodes each). One night `cache-03` lost its disk. The on-call engineer started a new
host, `cache-10`, swapped the hostname in the cluster config and redeployed the clients.
The expected cost was the dead node's share of keys, about a tenth of the cache. Instead
the hit rate fell twice as far, database read load spiked, and
the healthy nodes, which had lost nothing, also started missing on keys they had held
just before.

The simulation in this folder uses 100,000 product keys:
- `cache-03` owned **9,417** keys (9.4%). Those had to move: the node was gone.
- Rebuilding the ring from the new host list moved **18,491** keys (18.5%), and
  **9,074** of them came from healthy nodes that still had them cached.

## Root cause
Each node's ring positions (tokens) were computed from its hostname
(`md5("cache-03#0")`, `md5("cache-03#1")`, ...). The ring was not stored anywhere; every
client rebuilt it from the list of names. A replacement with a new name therefore got
100 brand-new tokens. Those tokens cut into ranges that healthy nodes owned, taking
their keys, while the dead node's old ranges fell to whichever neighbours came next on
the ring. Two moves happened where one was needed: the dead node's keys were scattered,
and an equal amount of healthy nodes' keys moved to the new host.

This is not the modulo-hashing problem (001) or uneven vnode weights (095): the ring was
consistent hashing done right, but a replacement was treated as a remove plus an
unrelated add.

## Solution
`replace_keeping_tokens()` treats the token table as cluster metadata, not as something
derived from hostnames:
- The current mapping token → node is kept as data (in the real system: in the
  coordination service or a config file that clients load).
- A replacement takes over the dead node's exact tokens, so it owns exactly the key
  ranges the dead node owned, and no healthy node's range changes.
- It refuses a dead node that is not on the ring and a "new" node that already owns
  tokens (that would silently merge two nodes' ranges onto one host).

Same keys: **9,417** keys move (only the dead node's), **0** are taken from healthy
nodes. This is what Cassandra's `replace_address` does: the new node assumes the
failed node's tokens.

## Trade-offs
- The token table becomes state that must be stored, versioned and distributed to every
  client; a client with an old table routes keys to the wrong node (problem 026, stale
  shard maps, covers detecting that).
- The replacement starts empty either way: the dead node's 9.4% of keys still miss
  until refilled. Warming it from the database or from a replica (064 covers gradual
  warm-up) reduces that.
- If the replacement has a different size than the dead host, keeping the same tokens
  also keeps the same share of keys. Resize afterwards by moving a few tokens at a time.
- Alternatives: stable logical node IDs (`slot-03`) hashed instead of hostnames give the
  same result without a table, as long as the operator reuses the slot ID.

## Run
```bash
python -m unittest -v test_solution.py
```
