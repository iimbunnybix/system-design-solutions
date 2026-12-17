# 115 · The network between two regions was full although almost nobody was editing anything

## Problem
A shop runs in two regions, Europe and America. Users can edit products in both, and each
region copies its changes to the other one.

After the second region was switched on, the traffic between them grew day by day, also at
night. The copy process was always busy and fell further and further behind. Some product
prices jumped between two values every few seconds, and nobody was editing them.

The tests show it on a small scale: **one** edit causes 1,000 messages in 1,000 rounds of
copying, and it would never stop. With 50 edits it is 50,000 messages.

## Root cause
The copy process forwarded **every** change it saw in its database. A change that arrived
from the other region is also a change in the database, so it was sent back:

`Europe -> America -> Europe -> America -> ...`

Every edit stayed on the road forever, so the traffic grew with each new one.

If both regions changed the same price at the same moment, two different values travelled in
opposite directions. Each one replaced the other on arrival, and the price flipped.

## Solution
Two rules in `Region.receive`:

1. **Do not forward what you received.** Only edits made by users in this region go into the
   outbox. The region where a change was made already has it. One edit is now one message.
2. **Both regions choose the same winner.** Each change has a version number and the name of
   the region where it was made. The higher version wins, and if they are equal, the region
   name decides. An old change that arrives late is ignored.

## Trade-offs
- If two people edit the same product at the same time, one edit is lost. For prices this is
  usually fine. For stock numbers it is not; they need a data type that can be merged.
- With three or more regions, "do not forward" works only if each region sends its changes
  directly to all others. In a ring, changes must be passed on until they come back to the
  region named in `origin`.
- Deleted rows need a "deleted" marker with a version. Otherwise an older change can bring
  the row back.
- Real databases offer the first rule ready to use. MySQL skips events with its own server ID,
  and PostgreSQL 16 can subscribe with `origin = none`. Check this setting before you switch
  on copying in both directions.

## Run
```bash
python -m unittest -v test_solution.py
```
