# 106 · Duplicate order IDs after NTP stepped the clock back and the ID service was restarted

## Problem
An order service generates Snowflake-style 64-bit IDs on each pod:
`| 41-bit ms timestamp | 10-bit worker ID | 12-bit sequence |`. Worker IDs
were unique (problem 053 fixed that), and the generator had the usual guard
from problem 002: if the clock reads earlier than the last timestamp used,
refuse to issue an ID.

One night a VM's clock had drifted 2 seconds fast, and NTP corrected it with
a **step** instead of a slew. The guard did its job and refused every ID, so
order creation returned 500s, the liveness probe failed and Kubernetes
restarted the container. The restarted process started with an empty memory,
read the corrected clock and issued IDs for the same 2 seconds of timestamps
again. Orders collided on the primary key; downstream systems without that
constraint (the warehouse feed, the analytics pipeline) merged pairs of
unrelated orders under one ID.

In the simulation (3 IDs per ms for 5 s, clock stepped back 2 s after 3 s,
process restarted on the first refusal), **6,000 of 15,000 IDs are
duplicates**: every ID issued during the replayed 2 seconds.

## Root cause
The "never go below the last timestamp" guard lived **only in process
memory**. Uniqueness of Snowflake IDs depends on a worker never reusing a
(timestamp, sequence) pair, and that is a property of the worker's whole
history, not of one process. A restart, a crash or a deploy during a backward
clock step erased the history. Refusing to issue IDs made it worse: it turned
a clock correction into errors that triggered exactly that restart.

## Solution
`MonotonicIdGenerator` makes the timestamp monotonic across both problems:

1. **Durable high-water mark.** Before using a timestamp above the stored
   mark, the generator persists `timestamp + 1 s` (a file, a database row or
   an etcd key). Reserving a second ahead means one write per second, not per
   ID: the 15,000-ID simulation writes the store **3 times**. A new process
   starts above the stored mark, whatever the wall clock says.
2. **No refusal inside a process.** If the clock stands still or goes back,
   the generator keeps the last millisecond and keeps counting the sequence.
   When the 4,096 sequence numbers of that millisecond are used up it borrows
   the next millisecond instead of waiting. In the simulation the IDs issued
   during the step run at most **1,999 ms** ahead of the wall clock, and the
   wall clock catches up 2 s later.
3. **A safety limit.** If the generator would have to run more than 10 s
   ahead of the clock, it raises `ClockTooFarBehind`: a clock that is that
   wrong needs a human, not silent drift.

Result for the same incident: **0 duplicates**, all IDs strictly increasing,
and no errors, so no restart is triggered in the first place. The tests also
restart the generator in the middle of a step and show that the new process
continues above the old IDs, while a restart with an empty store duplicates
every ID.

## Trade-offs
- **IDs can run ahead of real time.** After a step back (or a restart, which
  jumps to the reserved mark up to 1 s ahead) the timestamp inside an ID is
  slightly in the future. Anything that reads creation time from the ID sees
  that error; store a real `created_at` column if exact time matters.
- **The store must be durable and per worker.** If it is lost along with the
  worker ID (e.g. a new node takes over the same worker ID without the mark),
  the protection is gone; keep the mark next to the worker-ID lease.
- **Borrowing is capped by throughput.** At 4,096 IDs/ms a worker can absorb
  any step at modest rates, but sustained very high rates while the clock is
  behind push the generator further ahead until the safety limit trips.
- **Prevent big steps too.** Configure NTP/chrony to slew small offsets
  instead of stepping them after boot, and alert on large clock corrections
  (devops-cloud-solutions problem 016 covers clock-skew detection).

## Run
```bash
python -m unittest -v test_solution.py
```
