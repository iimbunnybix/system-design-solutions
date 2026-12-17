# 116 · The nightly job took eight hours instead of two, while 19 of its 20 machines had nothing to do

## Problem
Every night a travel company recalculates 240,000 hotel prices on 20 machines. The job
normally takes two hours. One night it took **eight**, and the website showed yesterday's
prices all morning.

19 machines were finished after two hours and then did nothing. Everybody waited for the last
one. It had a failing disk and worked at a quarter of the normal speed. It was not broken
enough for an alert: it answered its health check and made steady progress.

## Root cause
The work was divided **before the start**: 12,000 hotels for each machine. This is fair only
if all machines are equally fast. A job like this ends when its slowest part ends, so one
machine decided the time for all 20.

More machines would hardly have helped. With many machines it is even more likely that one of
them is slow on a given night.

## Solution
`run_job` cuts the work into pieces of 500 hotels and keeps them in **one shared list**. A
machine takes a piece, finishes it and comes back for the next one. Nobody has to know which
machine is slow: it simply comes back less often.

| Plan (one slow machine) | Time | Hotels done by the slow machine |
|---|---|---|
| Equal shares | 480 min | 12,000 |
| Pieces of 500 | **141 min** | 3,500 |
| Best possible time | 125 min | |

The times include six seconds for each request for a new piece.

## Trade-offs
- The size of the pieces matters. Pieces of 12,000 are the old plan again (480 min). With
  pieces of 10 the machines spend half of their time asking for work (248 min).
- At the end the job still waits for the last piece of the slow machine, up to 20 minutes
  here. MapReduce solved this by giving the last open pieces to a second machine as well and
  using whichever result comes first. This is safe only if doing a piece twice does no harm.
- A machine can die with a piece in its hands. The list must give a piece to somebody else if
  it is not finished in time (problem 025).
- Pieces can take different amounts of time, for example one hotel with 1,000 rooms. Small
  pieces help here too, but one giant item cannot be divided this way.
- The slow machine should still be found and repaired. Compare the finished pieces per
  machine and raise an alert for a clear outlier.

## Run
```bash
python -m unittest -v test_solution.py
```
