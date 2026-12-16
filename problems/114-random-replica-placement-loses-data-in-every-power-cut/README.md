# 114 · Every data-center power cut destroyed some customer files, although each file had three copies on three servers

## Problem
A storage service keeps three copies of each chunk of data on three different
servers. One broken server is routine: its chunks are copied again from the others.

Power cuts were different. They hit all servers at once, and a few servers never
started again, because of a dead disk or a broken power supply. After almost every
power cut, some chunks were gone for good and customers had to be told. The team had
assumed that losing all three copies of something was extremely unlikely.

The test calculates it for 30 servers and 10,000 chunks: if any three servers fail to
come back, the chance of losing data is **91%**.

## Root cause
Each chunk was placed on three servers **chosen freely at random**. There are 4,060
different trios of 30 servers. With 10,000 chunks, 3,699 of those trios hold all the
copies of at least one chunk. Whichever three servers die, they are probably one of
those trios.

Random placement looks safe because each single chunk is unlikely to be hit. But with
enough chunks, **some** chunk is nearly always hit. More data makes it worse.

## Solution
Allow only a few trios, called *copysets*:
- `build_copysets` shuffles the servers and cuts the list into groups of three. It does
  this twice, which gives 20 groups.
- `copyset_placement` puts each chunk on one of these groups.

Each chunk still has three copies. Now only 20 of 4,060 trios are dangerous, so the
chance of losing data drops from 91% to **0.5%**. Adding more chunks no longer raises
it.

## Trade-offs
- **Losses are rarer but larger.** In the rare bad case a whole group is gone, which is
  more than 400 of the 10,000 chunks in the test. The average amount lost over many
  years is the same. Most teams prefer this, because every incident has a fixed cost:
  finding the backup, restoring, informing customers.
- **Rebuilding is slower.** A dead server has only 3 or 4 partners to copy from, not 29.
  More shuffles give more partners and more risk, so `shuffles` is the setting to tune.
- Groups should also be spread over racks, so that one broken rack never holds a whole
  group. The example does not know about racks.
- Adding or removing servers means changing groups and moving data.
- Copies in a second data center, or backups, are still needed. Copysets lower the
  chance of loss; they do not remove it.

The idea comes from the paper "Copysets: Reducing the Frequency of Data Loss in Cloud
Storage" (Cidon et al., USENIX ATC 2013).

## Run
```bash
python -m unittest -v test_solution.py
```
