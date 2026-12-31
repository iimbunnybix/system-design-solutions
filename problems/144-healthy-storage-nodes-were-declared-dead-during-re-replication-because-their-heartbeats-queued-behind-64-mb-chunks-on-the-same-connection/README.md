# 144 · Healthy storage nodes were declared dead during re-replication, because their heartbeats queued behind 64 MB chunks on the same connection

## Problem
A distributed file store keeps 3 copies of every 64 MB chunk. When a disk
fails, the cluster manager tells the surviving nodes to copy the missing
chunks to new nodes. Each node sends a heartbeat to the manager every second
and is declared dead after 5 seconds of silence. After one disk failure, the
re-replication traffic made the manager declare **healthy** nodes dead, one
after another. Each false death started even more copying, and the cluster
spent two hours moving data it did not need to move while some files had
only one live copy.

In the tests a node sends one heartbeat a second over a 10 MB/s link and
queues three 64 MB chunks at 0.5 s. With the original connection the
manager hears nothing for **19.7 seconds** and declares the node dead.

## Root cause
Heartbeats and bulk data shared one TCP connection with one send queue,
and every message was written whole. A 64 MB chunk takes 6.4 s at 10 MB/s,
so the heartbeat sent at 1.0 s waited behind all three chunks and arrived
at 19.7 s (0.5 s + 3 × 6.4 s). The node was alive and busy, which is exactly
when it was misjudged. The failure detector measured "time since the last
heartbeat arrived", which here measured queue length, not liveness. This is
head-of-line blocking applied to a control signal.

## Solution
`framed_priority_link` changes how the connection is used:
- Bulk messages are split into 1 MB frames (64 per chunk).
- Before each frame the sender picks a ready **control** frame first, and
  only then the next bulk frame, the way HTTP/2 multiplexes streams over one
  connection.

A heartbeat now waits at most for the frame already on the wire plus its own
send time (about 0.1 s), so the longest gap the manager sees is **1.1 s** and
the node stays alive. The three chunks still finish at about 19.7 s: the
heartbeats take microseconds of link time.

## Trade-offs
- Framing adds per-frame headers and scheduling work; frames that are too
  small waste bandwidth, frames that are too large bring the delay back.
- A separate connection (or a separate network) for control traffic is a
  common alternative, but the two connections can still share a congested
  NIC or switch buffer; real systems also rate-limit re-replication so it
  cannot use the whole link.
- Treating any received data as proof of life also prevents this false
  death, but only for the receiver of the bulk stream, and a node stuck
  sending a single huge buffer could still look alive while its process is
  hung.
- The detector itself can be more tolerant (see the phi accrual detector),
  but adapting to long delays also slows detection of real failures.

## Run
```bash
python -m unittest -v test_solution.py
```
