# 143 · An acknowledged write was lost when one replica died, because the coordinator counted a retried ack from the same replica twice

## Problem
A payments team stores wallet balances in an in-house key-value store that
copies every write to 3 replicas and answers "saved" after 2
acknowledgements (N=3, W=2), so any single machine can fail without losing
data. During a network incident two replicas were cut off from the
coordinators for a few minutes, and the third was slow. Writes kept
succeeding. Then the slow replica's disk failed, and a reconciliation job
found top-ups that customers had been told were saved, which existed on
**no** surviving replica.

In the tests r1 answers in 150 ms and r2 and r3 are unreachable. The
original coordinator reports the write as saved at **250 ms** with only r1
holding it; losing r1 leaves **0** copies.

## Root cause
The coordinator resends a write to the replicas every 100 ms until it has a
quorum. r1 was slower than the retry interval, so it received the original
at 0 ms and the retry at 100 ms, stored the value once (writes are
idempotent) and acknowledged **both**. The coordinator kept a plain
`ack_count += 1`, so the second ack from r1 made the count 2 and the write
"durable". A quorum is a statement about how many **machines** hold the
data; counting messages only matches that when every replica acks exactly
once, which retries break.

## Solution
- `wait_for_quorum` keeps a **set** of replica names that acknowledged this
  write and succeeds only when the set has W members. With r1 alone it
  fails at the 500 ms deadline, so the client gets an error and can retry
  later, instead of a false "saved".
- Each ack carries the **write id**; an ack for an earlier write (a late
  reply after a previous retry) is ignored, as is an ack from a node that is
  not one of the key's replicas.
- A healthy cluster is not slowed down: with r1, r2 and r3 answering in 20,
  30 and 40 ms the write succeeds at 30 ms, when r2's ack makes the second
  distinct replica, and it survives losing any one replica.

## Trade-offs
- During a partition that leaves one replica reachable, writes now fail
  instead of "succeeding". That is the correct behaviour for W=2; systems
  that prefer availability use hinted handoff or sloppy quorums, and must
  then say clearly that such writes are not yet durable.
- The coordinator must keep per-write state (the set) until it decides;
  for a few replicas that is tiny.
- Real stores often send the retry only to replicas that have not answered
  and use request ids end to end; the set is still needed because a
  duplicate can come from the network or a proxy, not only from the
  coordinator's own retries.

## Run
```bash
python -m unittest -v test_solution.py
```
