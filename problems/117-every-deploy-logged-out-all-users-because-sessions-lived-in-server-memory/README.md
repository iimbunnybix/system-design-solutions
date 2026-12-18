# 117 · Every deploy logged out all users because sessions lived in server memory

## Problem
A ticket-booking site started as one web server that kept login sessions and shopping
carts in a dictionary in memory. When traffic grew, the team added servers behind a load
balancer and turned on **sticky sessions**, so each user always returned to the server that
held their session. It worked, and nobody revisited the design.

Later the team moved to continuous delivery with several deploys a day. Each deploy replaced
the servers one by one. Support tickets about "random logouts" and "my tickets disappeared
from the cart" spiked after every deploy, and during a big concert sale an autoscaler
scale-in logged out many people in the middle of checkout. Many did not come back.

The tests use 3 servers and 300 logged-in users:

- replacing one server logs out **100** users (the third that were stuck to it);
- a rolling deploy of all 3 servers logs out **all 300**.

## Root cause
The session was **state held in one process**. Sticky routing hid that during normal
operation, but it cannot keep a request on a server that no longer exists. When a server
stopped, its dictionary went with it; the balancer sent its users to another server, which
had never seen their session ID and treated them as logged out.

Every event that replaces a server triggers it: deploys, scale-in, crashes, host
maintenance. The more automated the operations became, the more often users lost their
sessions. Stickiness also spreads load badly: long-lived users pile up on old servers while
new servers get only new users.

## Solution
Make the web servers **stateless** and keep sessions in a shared store:

- `SharedSessionStore` stands in for Redis or a database table that every server uses.
  It stores the user and an expiry time per session ID.
- Reading a session moves its expiry forward (a sliding 30-minute idle timeout); an expired
  session is deleted on read.
- Any server can serve any request, so the balancer can use plain round-robin and servers
  can be replaced at any time. A logout on one server is seen by all of them.

The tests replace every server and check that no one is logged out, and that expiry and
logout still work.

## Trade-offs
- Every request now makes a network call to the store (typically well under a millisecond
  for Redis in the same zone). The store becomes a critical dependency: run it replicated,
  and decide what happens when it is down (most sites show a "please log in again" page).
- An alternative is a **signed session cookie** (or a JWT) holding the session data, so no
  server-side store is needed. It cannot be revoked before it expires without a server-side
  denylist, and cookies are limited to about 4 KB, so carts usually still need a store.
- Sticky sessions remain useful as a cache optimisation (warm local caches), but correctness
  must not depend on them.
- A small local cache in front of the shared store saves round trips but brings back the
  question of stale data: a logout on another server must invalidate it.

## Run
```bash
python -m unittest -v test_solution.py
```
