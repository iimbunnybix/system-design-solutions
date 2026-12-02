# 086 · A routine rolling kernel patch moved 48 TB across the storage network and doubled read latency for a day

## Problem
A 12-node storage cluster keeps 3 replicas of every shard; each node holds
about 2 TB. The operations team applies a kernel patch by rebooting nodes
one at a time (about 4 minutes per reboot, 1 minute between nodes). The
cluster's recovery logic treated a node that stopped heart-beating as lost:
it immediately started copying all of that node's replicas to the other
nodes. Four minutes later the node came back, its data was considered
stale, and rebalancing copied a full node's worth of shards back onto it.

In the reproduction the rolling patch of 12 nodes moves **48,000 GB**
(12 nodes × 2 TB out and back). The copy traffic competed with customer
reads for disks and network for many hours after the patch finished.

## Root cause
The recovery logic could not tell a **transient** absence (reboot, process
restart, short network blip) from a **permanent** loss (dead disk, dead
machine), so it treated every absence as permanent. Re-replication cost is
proportional to the data a node holds; catching a node up after a short
outage costs only the writes it missed, which is orders of magnitude less.

## Solution
`DelayedRecoveryPlanner` adds a **grace period** before re-replication
(the same idea as Elasticsearch `index.unassigned.node_left.delayed_timeout`
or HDFS's dead-node interval):

1. When a node goes silent the planner records the time and marks its
   shards as one replica short, but copies nothing yet.
2. If the node returns within 10 minutes, its disk is intact, so it only
   receives the writes it missed: 240 s × 20 MB/s = **4.8 GB** for one
   reboot.
3. If the node is still away after 10 minutes, it is treated as lost and its
   data is re-replicated once. If it shows up later it rejoins as an empty
   node.
4. The wait is skipped when 2 or more nodes (replication factor − 1) are
   down at once: then some shard may be left with a single live copy, and
   restoring redundancy matters more than saving bandwidth.

Result for the same rolling patch: **0 GB** of full copies and **57.6 GB**
of catch-up traffic (12 × 4.8 GB) instead of 48,000 GB.

## Trade-offs
- During the grace period the down node's shards have only 2 of 3 replicas.
  A truly dead node is re-protected 10 minutes later than before; the
  second-failure rule limits the risk but does not remove it.
- The grace period must be longer than a normal reboot or deploy and much
  shorter than the acceptable time at reduced redundancy. Many systems also
  let operators extend it explicitly for planned maintenance.
- Catch-up needs a way to know what the node missed: a replication log
  kept since it left, hinted handoff, or Merkle-tree comparison
  (see 015). If that log is truncated during a long outage, a full copy is
  needed anyway.
- The at-risk rule here counts down nodes cluster-wide, which is
  conservative. A real planner checks per shard whether any shard is
  actually down to one live replica.

## Run
```bash
python -m unittest -v test_solution.py
```
