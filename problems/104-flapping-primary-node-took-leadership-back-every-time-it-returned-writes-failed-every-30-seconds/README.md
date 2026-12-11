# 104 · Flapping primary node took leadership back every time it returned; writes failed every 30 seconds

## Problem
A three-node metadata cluster stores configuration and job assignments for a
data platform. One node is the leader and accepts all writes; electing a new
leader takes about 5 seconds, during which writes are rejected. Operators
had configured node priorities so the leader would normally run on node-1,
the biggest machine. One afternoon every service that wrote to the cluster
started failing in a regular rhythm: a few seconds of errors, then a short
calm, again and again. node-1's network card was failing, and the node lost
connectivity for about 10 seconds every 30. node-2 and node-3 were healthy the
whole time, yet the cluster was unavailable for writes about a third of the
time until someone shut node-1 down by hand.

In the simulation (10 minutes, node-1 up 20 s / down 10 s, 5 s failover)
the original election changes leader **39** times and rejects writes for
**200 s** (33%). The fix changes leader **once** and rejects writes for
**10 s** (the initial election plus one failover).

## Root cause
The election rule was "the highest-priority live node is the leader"
(the classic bully algorithm), applied continuously. It is **preemptive**: a
higher-priority node that comes back immediately takes leadership from a
perfectly healthy leader. With a flapping node, each flap causes two
failovers, one when it disappears and one when it returns, and each failover
costs a full write outage. The election optimised for "leader on the
preferred machine" over "leader stays put", and nothing measured whether a
returning node was actually stable.

## Solution
`sticky_leader` in `solution.py`:
1. **A healthy leader keeps its role.** A node coming back, however high its
   priority, does not trigger an election.
2. **Failover only when the leader is gone**: then the best node that is up
   right now takes over.
3. **Hand-back after a hold-down.** A higher-priority node can take
   leadership back only after it has been continuously healthy for 300 s, so
   a repaired node-1 does eventually lead again (the test shows
   node-1 -> node-2 -> node-1 after a repair), but a node that keeps flapping
   never qualifies.

## Trade-offs
- The leader may run on a smaller machine for a while. If that matters,
  schedule the hand-back as a planned, graceful transfer (leadership transfer
  in Raft) at a quiet time instead of automatic preemption.
- The hold-down delays the hand-back by 5 minutes after every recovery; tune
  it to be much longer than the typical flapping period you have seen.
- A flapping node is still a problem (it can disrupt quorum and
  replication). Alert on repeated membership changes and remove the node
  automatically after N flaps.
- Raft's PreVote and leader leases solve a related problem: a node that was
  partitioned should not disrupt a stable leader when it rejoins.

## Run
```bash
python -m unittest -v test_solution.py
```
