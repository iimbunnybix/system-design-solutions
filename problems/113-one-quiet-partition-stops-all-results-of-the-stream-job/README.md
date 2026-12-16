# 113 · The live order dashboard froze for the whole platform every night after one small market went to sleep

## Problem
A marketplace counts orders per minute with a streaming job. The orders arrive in
partitions, and each small market has its own. Every night the dashboard stopped at
the same minute for **all** markets, although orders kept coming in and the job used
CPU and reported no errors. In the morning all missing minutes appeared at once. On
some nights the job ran out of memory first.

The test replays one hour with four partitions. One of them sends nothing after the
second minute. The job publishes **1 minute out of 59** and keeps the other finished
minutes in memory.

## Root cause
Events can arrive late, so the job must decide when a minute is complete. It uses a
**watermark**: the smallest event time that any partition has reached. A minute is
published when the watermark has passed its end.

That rule cannot tell two situations apart:
- a partition that is **slow** and still has old events to deliver, so waiting is right;
- a partition that has **nothing to send**, so waiting never ends.

The quiet market's event time stood still, so the smallest value stood still, and the
whole job waited for a partition that had nothing to say.

## Solution
- The job remembers when each partition last sent something. After 30 seconds of
  silence (`IDLE_AFTER_SECONDS`) the partition is **idle** and is ignored when the
  watermark is calculated. The same replay now publishes all 59 finished minutes.
- A partition that is behind but still sending is not idle, so the job waits for it as
  before.
- When an idle partition returns, the watermark does not move back. Its events for
  minutes that are already published are counted in `late_events`, not silently lost.
- If every partition is idle, the watermark stays where it is.

## Trade-offs
- The limit is a compromise. If it is short, a partition with a brief network problem
  is treated as idle and its events become late. If it is long, the dashboard stops for
  that long each time a market goes quiet.
- Silence does not prove that there is nothing to send. A broken producer looks the
  same, so alert when a partition that should be busy becomes idle.
- If all partitions go quiet, the last minutes stay open until the next event arrives.
- Producers can send a small heartbeat event with the current time. That is more exact
  than guessing from silence, but every producer has to do it.
- Flink has this built in (`WatermarkStrategy.withIdleness`). It is off by default, so
  check your job even if you use a framework.

## Run
```bash
python -m unittest -v test_solution.py
```
