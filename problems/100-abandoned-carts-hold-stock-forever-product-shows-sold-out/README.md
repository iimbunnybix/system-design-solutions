# 100 · A limited sneaker drop showed "sold out" within minutes, but only a quarter of the pairs were ever sold

## Problem
A store sells limited product drops. To avoid overselling, adding a drop
item to the cart reserves one unit, and checkout turns the reservation into
a sale. The product page shows "sold out" when no unreserved units are left.

For a 100-pair drop, the page flipped to "sold out" early in the launch.
Hours later the warehouse still had most of the pairs: the inventory table
showed them as reserved, by carts that had not been touched since the first
minutes. Support was flooded by shoppers who could not buy, resellers
claimed the drop was a fake, and the team had to release stock by hand with
a database update.

In the simulation (1,000 shoppers add the item at random times over two
hours; 30% check out 1-10 minutes later, the rest abandon; seed 7), the
original design **sells 27 of 100 units and turns away 900 shoppers**, and
ends the day with 0 units "available" and 73 held by abandoned carts.

## Root cause
**Reservations had no expiry.** A reservation was released only by
checkout, so every abandoned cart kept its unit forever. Cart abandonment
is the normal case in e-commerce (industry surveys put it around 70%), so
most of a scarce item's stock ended up in dead carts.

## Solution
Make each reservation a **lease** (`LeasedInventory`):

- `reserve` holds units until `now + RESERVATION_TTL_S` (15 minutes).
- `touch` is called on checkout activity (opening the payment page,
  entering the address) and extends the lease, so active buyers are not
  cut off mid-payment.
- `checkout` succeeds only on a live lease; after expiry it raises
  `ReservationExpired` and the shopper must add the item again (it may
  be gone).
- Expired leases are released **lazily on every read** of available
  stock, and by `release_expired`, run by a periodic sweeper to keep the
  table small. Correctness does not depend on the sweeper running on time.

In the same simulation the lease version **sells 95 of 100 units**
(696 shoppers still see "sold out", because demand really did exceed
supply). It never oversells: a unit is either sold, in a live lease, or
available.

## Trade-offs
- The TTL is a business choice: too short and slow buyers lose their item
  at the payment step; too long and stock is stuck in dead carts. Extending
  on activity lets the base TTL be short.
- A buyer whose lease expired during payment can be charged for an item
  that is gone; the payment step should re-check (or `touch`) the lease
  right before capturing money and void the authorization if it fails.
- Expiry uses the inventory service's clock. In a distributed store, keep
  the expiry check on one authority (the database row) rather than
  comparing clocks across services.
- Alternatives: reserve only at checkout start instead of add-to-cart
  (fewer dead holds, but shoppers learn of sell-out later), or a queue /
  lottery for very hot drops.

## Run
```bash
python -m unittest -v test_solution.py
```
