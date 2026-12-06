# 094 · A fourth coordination node was added "for redundancy", and the next zone outage stopped every write in the platform

## Problem
A platform's coordination cluster (Raft-based, like etcd or ZooKeeper) stores
leader leases, feature flags and the service registry. It ran three voters in
two availability zones: two in zone-a, one in zone-b. After a zone-a outage
took the cluster down, the team "added redundancy" by putting a fourth voter
in zone-b, so each zone had two.

Months later zone-b lost power for 40 minutes. Zone-a's two voters were
healthy, but the cluster refused every write: no leader could be elected,
leases expired, services could not register new instances and deploys
stopped. Before the change, the same zone-b outage would have been harmless.

## Root cause
**A Raft cluster needs a majority of all its voters, and a fourth voter
raised that majority from 2 to 3.** With 2 + 2, losing either zone leaves
2 voters, below the majority of 3. Even numbers never add tolerance: 4
voters survive one failure, exactly like 3 (and 6 like 5), but there are more
machines that can fail. With independent failures where each voter is down
1% of the time, writes stop with probability 0.000298 for 3 voters and
0.000592 for 4: the "redundant" cluster is about twice as likely to be down.

Two zones can never give zone tolerance: whichever zone holds at least half
the voters takes the majority with it.

## Solution
`solution.py` checks a layout before it is applied, and plans a safe one:

- `layout_problems` reports an even voter count and every zone whose loss
  leaves fewer than a majority of voters. For the 2 + 2 layout it reports
  all three problems; for 2 + 1 it reports zone-a.
- `plan_layout` only produces odd voter counts across at least three zones,
  spread round-robin, and checks that losing any one zone leaves a majority
  (5 voters → 2 + 2 + 1, 7 → 3 + 2 + 2). It raises an error instead of
  returning a layout that looks redundant but is not.
- The third zone does not need a full data node: a small voter (a "witness"
  or tiebreaker) is enough. 2 + 2 + 1 survives any one zone outage and any
  two node failures; writes stop with probability 0.0000099 at the same 1%
  per-node failure rate, 30 times less often than 3 voters.

## Trade-offs
- More voters make writes slower: each write waits for the majority, and the
  third zone may be farther away. 5 voters is a common upper bound; beyond
  that, add non-voting members (learners, observers) for read capacity.
- A witness in a third zone or region still needs a reliable network path;
  if it is unreachable at the same time as a zone, the cluster stops.
- The probability numbers assume independent failures. Real failures are
  correlated (a zone, a bad deploy, a full disk on every node), which is why
  the zone check matters more than the node count.
- If only two zones exist, the honest options are an external tiebreaker
  (a third site or cloud region), or accepting manual failover with a
  documented, fenced procedure for forcing a new cluster from the survivors.

## Run
```bash
python -m unittest -v test_solution.py
```
