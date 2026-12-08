# 097 · Two customers were told they won the same giveaway, and replicas showed a different winner than the primary

## Problem
A promotions service runs hourly giveaways on a primary database with two
read replicas. The draw endpoint writes "pick a random winner from these 40
entrants" to the primary, and the winner page and the notification job read
from replicas. Every draw also issues a promo code that expires one hour
after it is created.

After a primary failover, support got complaints from people who had been
emailed "you won" but whose prize was given to someone else, and from people
whose promo code was "expired" on one page and valid on another. Replication
monitoring showed no errors and no lag alerts the whole time.

In the simulation (500 draws, 2 replicas, each replica applying writes 0–3 s
after the primary), replica 1 ends up with a **different winner for 492 of
500 giveaways** and a **different expiry for 372 of 500 codes**; 864 of its
1,500 rows disagree with the primary (854 on replica 2). The 500 plain
`status = "drawn"` writes all match.

## Root cause
**Statement-based replication of non-deterministic writes.** The primary
shipped each *command* to the replicas, which ran it again. "Pick a random
winner" used each server's own random generator, and "expires in one hour"
used each server's own clock at the moment it applied the write, which on a
lagging replica is a few seconds later. Every replica "successfully applied"
every statement, so nothing reported a failure: the data was simply
different. When a replica was promoted, its winners became the truth.

Deterministic writes (`set_value`) replicate correctly, which is why most
data looked fine and the bug stayed hidden.

## Solution
**Row-based replication**: the primary runs each command once and ships the
exact row values it wrote (`execute_statement` returns them); replicas only
`apply_changes`. Randomness and "now" are resolved once, on the primary, so
replicas and the primary are identical (0 differing rows in the tests) no
matter how late each replica applies.

`table_checksum` (SHA-256 over sorted rows) is the safety net: comparing
checksums between primary and replicas is a cheap periodic check that would
have caught the divergence on day one.

## Trade-offs
- Row-based logs are bigger: one bulk `UPDATE` touching a million rows ships a
  million row images instead of one statement. MySQL's `MIXED` format uses
  statements when they are safe and rows otherwise, at the cost of the server
  having to classify every statement correctly.
- An alternative is to make commands deterministic before logging (compute
  the winner and timestamp in the application and write literal values).
  That works with any replication format, but every developer must remember
  it for every new write.
- Checksums detect divergence after the fact; they do not repair it.
  Repair still needs a resync from the primary (or a Merkle-tree diff, see
  problem 015) and they must be compared at the same log position.
- Lag still exists: a replica may not have the winner yet. That is a
  freshness problem (see problem 005), not a correctness one.

## Run
```bash
python -m unittest -v test_solution.py
```
