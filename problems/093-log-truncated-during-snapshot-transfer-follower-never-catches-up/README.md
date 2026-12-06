# 093 · A rebuilt replica downloaded the leader's snapshot 30 times in an hour and never rejoined, leaving the cluster one failure away from losing writes

## Problem
A three-replica metadata store (Raft-style replicated log) lost one replica's
disk. The replacement node started empty and began catching up from the
leader: download a snapshot of the leader's state, then replay the log
entries written since. The cluster commits about 2,000 writes a second, and
copying the snapshot over the throttled replication link takes about
120 seconds.

The new replica never rejoined. Its logs showed the same cycle over and over:
"snapshot installed at index N", then "leader: entry N+1 not available,
sending snapshot". The leader's network graph showed a full snapshot leaving
every two minutes. For the whole incident the cluster ran on two of three
replicas: one more failure would have stopped every write, and the snapshot
traffic was slowing the leader's disk for normal requests.

## Root cause
**The leader truncated its log by size alone, ignoring a replica that still
needed those entries.** It kept only the newest 100,000 entries, which is
50 seconds of writes. A snapshot taken at index S takes 120 seconds to copy,
and by the time it lands the leader has written 240,000 more entries and
deleted everything up to about S + 140,000. The replica asks for entry S + 1,
which is gone, so the leader starts a new snapshot, which is just as stale
when it arrives.

The loop happens whenever the transfer takes longer than the retention
window. In the simulation a 50-second transfer catches up after one snapshot,
and a 51-second transfer never does.

## Solution
`solution.py` pins the log for a replica that is catching up:

1. When the leader starts a snapshot for a replica, it records a pin at the
   snapshot's index. `LeaderLog.truncate` never deletes entries after a pin,
   even if they are older than the retention window.
2. As the replica replays entries, the pin moves forward with it, so the
   leader can delete what the replica already has.
3. The pin is removed when the replica is caught up, and normal retention
   resumes.
4. A pin that holds back more than `MAX_PINNED_ENTRIES` (1,000,000 entries,
   500 seconds of writes) is dropped, so a replica on a hopeless link cannot
   fill the leader's disk; that catch-up fails visibly instead.

Simulation (2,000 writes/s, retention 100,000 entries, replica replays
10,000 entries/s, one hour):

| Policy | Snapshots sent | Caught up after | Most entries on leader's disk |
|---|---|---|---|
| Truncate by size only | 30 | never | 100,000 |
| **Pin while catching up** | **1** | **150 s** | **240,000** |

150 s is the 120-second transfer plus 30 seconds to replay the 240,000
entries written meanwhile at a net 8,000 entries/s. With a 500-second
transfer the pinned version still catches up (at 625 s); at 600 seconds the
pin passes the disk budget and is dropped, and the log never exceeds
1,000,000 entries.

## Trade-offs
- Pinning costs leader disk while a replica catches up. The budget must
  cover the expected transfer time times the write rate; a faster link or
  smaller snapshot shrinks it.
- Pinning only helps if the replica replays faster than the cluster writes.
  If it cannot, no retention setting is enough; throttle writes or add
  replay capacity.
- One pin per catching-up replica; several slow replicas can together hold a
  lot of log. Budget the total, not just each pin.
- Alternatives: size retention from the measured snapshot transfer time
  (simple, but wastes disk all the time), stream the snapshot and the new
  log entries in parallel, or catch up from another follower's log
  (Kafka-style replica fetching, or etcd learners) so the leader is not the
  only source.

## Run
```bash
python -m unittest -v test_solution.py
```
