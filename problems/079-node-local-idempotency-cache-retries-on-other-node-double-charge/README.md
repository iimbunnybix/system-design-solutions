# 079 · Customers charged up to four times for one order after the payment API scaled from 1 node to 4

## Problem
A food-delivery app's payment API used idempotency keys: the app sends the
same `Idempotency-Key` header when it retries a checkout after a timeout.
For a year this worked. Then, ahead of a festival sale, the API was scaled
from one node to four behind a round-robin load balancer. During the sale,
when the payment provider slowed down and the app retried, chargeback and
"charged multiple times" tickets spiked. Some customers were charged once
per attempt, up to four times for one order.

## Root cause
Each node stored seen keys in **its own process memory**. Idempotency only
works if every attempt for a key sees the same record. With round-robin,
a retry usually lands on a node that has never seen the key, so it charges
again. In the reproduction, 1 request plus 3 retries to a single node gives
1 charge. The same 4 attempts across 4 nodes give **4 charges**. The
design had a hidden assumption, "all requests for a key reach the same
process", which scaling out broke.

## Solution
`SharedIdempotencyStore` is one store used by all nodes, with an **atomic
insert-if-absent** (`reserve`), like Redis `SET key value NX` or a
unique-key `INSERT` in the database:
1. The first attempt reserves the key as `in_progress` and charges once.
2. A duplicate arriving while that is still running gets **409**, so it does
   not race the first attempt.
3. A later duplicate gets the stored response, with the same `charge_id`.
4. If the provider call fails *before* charging, the key is released so the
   retry can go through.

Four attempts across four nodes give exactly 1 charge, and so do 8
simultaneous duplicates on 8 threads.

## Trade-offs
- The shared store is now on the payment path. Its latency adds to every
  checkout, and if it is down, payments must fail closed rather than skip
  the check.
- A node that crashes after reserving leaves the key stuck `in_progress`.
  Give reservations a lease (TTL) longer than the provider timeout.
  Better still, pass the same key to the provider, if it supports
  idempotency keys, so a charge that may or may not have happened can be
  reconciled.
- Sticky sessions (hash on the key at the LB) would hide the bug, but
  break again on any node restart or rebalance. Don't rely on them for
  correctness.
- Store and compare a request fingerprint too, so a key reused with a
  different amount is rejected instead of replayed.

## Run
```bash
python -m unittest -v test_solution.py
```
