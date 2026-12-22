# 126 · The most-read help articles became slow because storage tiering moved documents to cold storage by age instead of by last access

## Problem
A SaaS company's help centre serves millions of article views a month. To cut storage costs, a
nightly job moved every document older than 90 days to a cheaper storage tier. Reads from that
tier are slower and are billed per request.

The day after the job was switched on, the help centre's page-load time jumped and the storage
bill went **up**, not down. The most-viewed articles ("Reset your password", "Update your
card") were among the oldest documents in the system, so they were all in the slow tier, and
every customer view paid the cold-read latency and request fee. Meanwhile new drafts that
nobody had opened yet sat in the expensive fast tier.

## Root cause
The job used **age as a stand-in for use**. For help articles, documentation and product
images, the opposite is often true: the oldest items are the most popular because they
describe the basics. In the simulation (two popular old articles read 60 times a day, one old
FAQ read once, one new draft, 60 days) the age rule serves 3,541 of 3,601 reads from the cold
tier; only the 60 reads of the first day, before the first nightly run, are hot.

## Solution
`access_based_tier` decides from **reads**, with two different thresholds:

- **Demote** a hot document after `IDLE_DAYS_BEFORE_COLD = 30` days without a read (a document
  never read counts from its creation).
- **Promote** a cold document back to hot once it is read `PROMOTE_READS = 3` times within
  `PROMOTE_WINDOW_DAYS = 7` days. A single stray read (a crawler, one search hit) is served
  from the cold tier and changes nothing.

The gap between the two rules is **hysteresis**: a document must be clearly busy to come back
and clearly idle to leave, so it does not bounce between tiers every night (moves cost money
too). In the same simulation, only the single read of the old FAQ is cold, the popular articles
never move, and the two quiet documents are demoted once each.

## Trade-offs
- The system must record reads per document. Recording every read in the primary database is
  expensive; sample them, aggregate access logs nightly, or keep a "last read day" that is
  updated at most once per day.
- Thresholds depend on the price model: with per-request fees on the cold tier, a document
  read a few times a month may already be cheaper to keep hot. Compute the break-even
  (storage saved versus cold reads paid) per tier.
- Managed options exist: Amazon S3 Intelligent-Tiering moves objects by access pattern instead
  of age, and caches or CDNs in front of the cold tier absorb popular reads. Plain lifecycle
  rules ("transition after N days") are age-based and have exactly this problem.
- A sudden spike on a cold document (an outage sends everyone to one article) still pays cold
  reads until promotion; a cache in front of storage covers that window.

## Run
```bash
python -m unittest -v test_solution.py
```
