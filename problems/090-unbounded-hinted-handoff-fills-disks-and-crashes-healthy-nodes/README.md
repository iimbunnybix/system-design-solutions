# 090 · One storage node was down for a few hours, and then two healthy nodes crashed with full disks and writes started failing

## Problem
A document store runs as a Dynamo-style cluster of 5 nodes. Every key lives
on 3 of them (its preference list), and a write succeeds when 2 replicas
acknowledge it. While a replica is down, the coordinator of each write
stores a **hint** (a copy of the write meant for the dead replica) and
replays it when the replica comes back. This keeps writes available during
short outages without waiting for a full repair.

One night node 0 lost its network card and stayed down until the morning.
After about four hours, nodes 1 and 3 ran out of disk and crashed as well.
With two of three replicas gone for many keys, writes started failing with
"quorum not reached", and the on-call engineer was paged for a cluster-wide
outage that started as a single dead machine. When node 0 came back it was
still missing tens of thousands of documents, and nothing recorded that it
needed repair.

In the simulation (500 writes per minute of 64 KiB documents, 1.5 GiB of
free disk per node, node 0 down for 6 hours), nodes 1 and 3 crash at minutes
**244** and **245**, **45,811** writes fail, and after node 0 returns it is
missing **49,154** keys with no repair scheduled.

## Root cause
Hints were stored **without any limit in time or space**. Node 0 is in the
preference list of 3/5 of all keys, so 300 hints per minute (18.75 MiB) were
spread over the three nodes that coordinate those keys: 6.25 MiB per minute
each, enough to fill 1.5 GiB in about 246 minutes. Hints are a buffer for
short outages, but the code treated them as durable storage for an outage of
any length. The cost of one failure grew linearly with its duration and was
paid by the healthy nodes, turning one failure into three. The hints held by
the crashed nodes were lost too, which is why node 0 came back incomplete
with no trace of what it missed.

## Solution
`HintPolicy` in `solution.py` bounds hinted handoff, as Cassandra does with
`max_hint_window` and hint storage limits:

1. **Time window**: hints are stored only while the target has been down for
   less than `max_hint_window_minutes` (60 here). After that the outage is
   no longer "short", and hints would only grow.
2. **Space budget**: a node never holds more than `hint_budget_bytes` of
   hints (1 GiB here), whatever the window, so hints cannot fill the disk.
3. **Dropped hint means repair**: when a hint is not stored, the target is
   added to `needs_repair`. After it returns, `repair` (a stand-in for the
   Merkle-tree anti-entropy repair of problem 015) copies everything it
   missed from its peers.
4. A hint never counts towards the write quorum, so bounding hints does not
   change which writes succeed.

In the same 6-hour outage no node crashes, no write fails, the largest hint
store is about 378 MiB, **89,925** hints are dropped, and node 0 is marked for
repair. After recovery, `repair` copies exactly those **89,925** keys and
node 0 is complete. A 20-minute outage stays within the window: **6,099**
hints are replayed and nothing needs repair.

## Trade-offs
- A long outage now needs a full repair, which reads a lot of data on the
  peers and takes time. That cost is paid once, after the outage, by a
  process you can schedule and throttle, instead of by crashing nodes.
- Until it is repaired, the returning node serves stale or missing data to
  reads at consistency level ONE. Use quorum reads (problem 014) or keep the
  node out of the read path until repair finishes.
- Replaying many hints at once can overload the returning node; real systems
  throttle hint delivery. This model replays instantly.
- The window and budget must fit your disk: budget below free space minus a
  safety margin for compaction, window shorter than budget ÷ hint rate.
- Hints are stored only on the coordinator here; a crash of the coordinator
  still loses its hints, which is one more reason the repair path must
  exist and be run regularly.

## Run
```bash
python -m unittest -v test_solution.py
```
