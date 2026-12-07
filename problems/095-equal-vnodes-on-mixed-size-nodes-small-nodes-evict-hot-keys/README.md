# 095 · After bigger cache nodes joined the cluster, the hit rate fell and the old nodes ran out of memory while the new ones sat mostly empty

## Problem
A session and profile cache runs on a consistent-hash ring of in-memory
nodes. Six old nodes have room for about 10,000 entries each (in production
units: tens of GB). To grow the cluster the team added two new nodes with
**4x the memory** each and joined them to the ring with the same config as
the old ones: 160 virtual nodes (vnodes) per node.

Within a day the hit rate dropped and database read load jumped. The old
nodes were at their memory limit and evicting entries all the time,
including hot user profiles, while dashboards showed the expensive new
nodes at around 40% memory used. Adding capacity had made the cache worse
for the first time.

## Root cause
**A node's share of keys is set by its share of vnodes, not by its
memory.** With 160 vnodes on every node, each of the 8 nodes owns about 1/8
of the ring, so each gets about 15,000 of the 120,000-key working set. That
is 150% of a small node's memory and under 40% of a big one's.

Measured with 120,000 seeded keys (`KEY_SEED = 42`):

| | Equal vnodes (160 each) | Weighted vnodes (160 / 640) |
|---|---|---|
| Keys on a small node | 14,328 – 15,830 | 8,000 – 9,388 |
| Keys on a big node | 14,472 – 15,949 | 33,055 – 34,992 |
| Fill ratio (keys / capacity), fullest node | 1.583 | 0.939 |
| Fill ratio, emptiest node | 0.362 | 0.800 |
| Keys that do not fit in memory | 29,579 | 0 |
| Working set that fits (upper bound on hit rate) | 75.4% | 100% |

The cluster as a whole had room for 140,000 entries, so the working set
(86% of that) fit comfortably; it was just placed on the wrong nodes.

## Solution
`solution.py` derives the vnode count from capacity instead of using one
constant:

- `weighted_vnode_counts` gives the smallest node 160 vnodes and every
  other node `160 × capacity / smallest_capacity`, so a 4x node gets 640.
  Each node's share of the ring, and so of the keys, follows its share of
  the cluster's memory.
- `measure_load` places a seeded set of keys and reports each node's
  `fill_ratio` (keys divided by what fits) and evictions, so the before and
  after can be compared with the same keys. With weights every node lands
  between 0.80 and 0.94 of its own memory.
- The ring itself is unchanged: weighting only changes how many points each
  node puts on it, so lookups and the "only move a small share of keys when
  membership changes" property of consistent hashing stay the same.

How this differs from related problems in this repo:
- **001 (consistent-hashing-cache-scaling)** is about modulo hashing
  remapping almost every key when a node is added; its ring has a weight
  option but the incident and tests are about how many keys move.
- **034 (bounded-load-consistent-hashing)** handles one hot tenant sending
  far more *requests* than others to identical workers, by capping load per
  node at lookup time; here keys are spread evenly, but the nodes' *capacity*
  differs.
- **076 (adjacent-vnodes)** is about replicas landing on the same physical
  machine; this problem has no replication at all.

## Trade-offs
- Weights must track reality. If a node's memory changes (new instance
  type, another process on the box), its vnode count has to change too,
  and changing it moves keys, like adding a node does. Derive weights from
  the node's configured memory in one place, not by hand.
- Vnode counts are rounded and ring placement is still random, so fill
  ratios vary (0.80 to 0.94 here). More vnodes per unit smooth this out at
  the cost of a larger ring in every client.
- Capacity is not the only resource: a 4x-memory node now also gets 4x the
  requests. If its CPU or network did not grow 4x, weight by the scarcest
  resource, or combine weights with bounded loads (034).
- Alternatives: keep all nodes the same size (simplest; run two smaller
  instances on each big host), or use rendezvous hashing with weights, which
  needs no vnodes but costs O(nodes) per lookup.

## Run
```bash
python -m unittest -v test_solution.py
```
