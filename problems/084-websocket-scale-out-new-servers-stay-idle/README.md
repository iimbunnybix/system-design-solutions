# 084 · We doubled the WebSocket gateways mid-event, but the 4 new servers sat idle while the old 4 stayed at 95% CPU

## Problem
A live-sports app pushes scores and chat over WebSockets through a fleet of
gateway servers behind a load balancer. During a final, 40,000 fans were
connected to 4 gateways, 10,000 each. A gateway reaches 100% CPU at about
10,500 connections, so all four ran at **95% CPU**, with message delivery
lagging by seconds. The on-call engineer scaled the fleet to 8 servers.

Nothing improved. The 4 new servers received only the trickle of fans who
happened to connect after the scale-out, while the old 4 kept everyone who
was already connected. In the simulation (10-second ticks, 0.05% of clients
leaving and as many joining per tick, round-robin balancer), an hour later
the old servers still hold **9,100 connections each (87% CPU)** and the new
ones **900 each (9% CPU)**. The fleet never gets within 10% of the fair share
of 5,000 per server.

## Root cause
A load balancer balances **connections, not load**: it picks a server only
when a connection opens. HTTP requests last milliseconds, so a new server
fills up almost immediately. A WebSocket can stay open for hours, so the
assignment made before the scale-out stays in place. Adding capacity
without moving existing connections changes nothing for the clients that
are already connected. (This is a different failure from problem 046, where
a least-loaded balancer *over*-fills a new node, and problem 048, where IP
affinity pins many clients to one backend.)

## Solution
`rebalance_tick` runs on every tick (every 10 s) next to the gateways:
1. compute the fleet average, counting clients that are currently
   reconnecting, and a threshold of **average + 10%**;
2. each server above the threshold asks its **oldest** connections to
   reconnect, sending a close frame with an application code (4000,
   "reconnect") that the client treats as "come back soon", not as an error;
3. the client waits a **random 1-3 tick jitter** (seeded in tests) and
   reconnects through the load balancer, which spreads it like any new
   connection;
4. each server closes at most **200 connections per tick** (2% of a full
   server), so a scale-out never causes a reconnect storm of TLS handshakes,
   authentication and resubscriptions;
5. connections older than a **maximum age** (2 hours) are recycled under the
   same cap, so connections keep spreading even when every server is just
   under the threshold (after 1,000 ticks all 8 hold 4,999-5,000), and
   long-lived sockets do not pin old deploys.

In the same scenario the busiest server is within 10% of fair share from
**tick 57 (9.5 minutes)** on, and it stays there. No tick asked more than
**800 clients** (4 servers x 200) to reconnect. After an hour the servers
hold 5,348-5,349 (old) and 4,651-4,652 (new) connections, about 51% and 44%
CPU.

## Trade-offs
- Every reconnect costs the client a short gap and costs the server a
  handshake. Clients must resume from a sequence number or offset so no
  message is lost, which needs server-side buffering or a replayable stream.
- With a round-robin balancer about half of the moved clients land back on
  an old server, so the hour above took **35,469 reconnects** to move
  roughly 18,600 connections net. A least-connections balancer for
  reconnects would need fewer, but on its own it can herd onto new nodes
  (problem 046); the per-tick cap is what keeps either safe.
- The tolerance band means the fleet settles *at* the threshold (5,349 vs.
  5,000), not perfectly even. A smaller band moves more connections for
  little gain; the max-age recycling evens the rest out over hours.
- Connection count is a proxy for load. If some clients (e.g. chat
  moderators) cost much more than others, shed by measured CPU or message
  rate instead.
- Alternatives: have clients reconnect on a timer (simpler, no fleet view),
  or run gateways behind a pub/sub layer so any server can serve any client
  and moving a socket is cheap.

## Run
```bash
python -m unittest -v test_solution.py
```
