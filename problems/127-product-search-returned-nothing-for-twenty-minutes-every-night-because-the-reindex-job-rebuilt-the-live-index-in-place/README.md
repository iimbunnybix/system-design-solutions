# 127 · Product search returned nothing for twenty minutes every night because the reindex job rebuilt the live index in place

## Problem
A home-goods shop rebuilds its product search index every night from the catalogue
database (about 200,000 products, loaded in batches of 1,000), to pick up price,
stock and title changes. Customers in other time zones complained that search "randomly"
found nothing: "lamp" returned zero results for about twenty minutes each night, and one
night, after the job was killed by a deploy halfway through, search was missing most
products until the following night. Search drives roughly half of the shop's orders.

## Root cause
The job **deleted the index the site queries**, recreated it with the same name and
bulk-loaded into it. For the whole load, live searches ran against an empty, then
half-filled index. Because products were loaded in catalogue order, whole categories were
missing until their batches arrived: in the tests a "lamp" search returns 0 results after
each of the first four batches and only finds all 500 lamps after the last one. A crash
part-way leaves the live index permanently half-filled (2,000 of 5,000 documents in the
tests), and there is no previous copy to fall back to.

## Solution
- The site queries an **alias** (`products`), never an index name.
- Each rebuild loads into a **new versioned index** (`products_v2`, `products_v3`, ...)
  while the alias keeps pointing at the old, complete one.
- The new index is **checked** before going live: it must hold every exported document
  and must not shrink below 95% of the live index (a broken export is rejected).
- The alias is moved in **one atomic update** (in Elasticsearch/OpenSearch, a single
  `_aliases` request with `remove` and `add` actions), so every search sees the old or the
  new index, never neither. The old index is deleted only after the swap.
- A failed or crashed build is thrown away; the old index stays live.

In the tests the "lamp" search returns all 500 results after every batch of the rebuild.

## Trade-offs
- Two copies of the index exist during a rebuild, so the cluster needs room for twice
  the index size.
- Changes made during the rebuild are missing from the new index unless they are also
  written to it (dual writes) or replayed from a change log after the swap.
- Keeping the previous index for a while instead of deleting it immediately allows an
  instant rollback by moving the alias back.
- Full nightly rebuilds are often unnecessary; incremental updates from change events
  keep the index fresh and leave full rebuilds for mapping changes.

## Run
```bash
python -m unittest -v test_solution.py
```
