# 123 · After the balance service was rebuilt, every wallet showed only its last transaction as the balance

## Problem
A wallet service publishes each deposit and payment to a log topic (as in Kafka), with the
wallet ID as the key. Other services add up these messages to get the balances. This worked
for months.

Then the balance service moved to a new database and rebuilt all balances from the topic.
A customer who had put in $100 and $50 and spent $3 now had a balance of **-$3**. Payments
were refused for almost everyone.

In a seeded test with 1,000 wallets and 20 transactions each, **all 1,000** rebuilt balances
are wrong.

## Root cause
The topic was set to **compaction**. This clean-up keeps the newest message for each key and
deletes the older ones. It is meant for messages that contain the *complete current value*,
such as "the address is now X".

These messages contained *changes*, such as "minus $3". Of 20,000 messages only 1,000 were
left, one per wallet, and the sum of one change is that change.

Running services never noticed, because they had read each message before it was deleted.
Only somebody who starts from the beginning sees the gap.

## Solution
Use two topics with different content:

| Topic | Content | Clean-up |
|---|---|---|
| history | every change | keep all messages |
| balances | complete balance after each change | compaction |

- A rebuild from either topic now gives the correct balances. The compacted one is short
  (1,000 messages instead of 20,000), so new services start quickly.
- `WalletWriter` checks both topics when it starts and refuses to write changes to a
  compacted topic, before anything is lost.

## Trade-offs
- The history grows without limit. Move old parts to cheap storage, and check that "keep all"
  is really set, because many systems delete messages after a few days by default.
- The two topics must be written together. If the writer crashes between the two messages,
  they disagree. Use a transaction, or derive the balances topic from the history.
- Only one writer may handle a wallet at a time, because it computes the new balance itself.
- Deleted messages cannot be brought back. The balances had to be restored from the old
  database, so keep the old store until the rebuilt one has been compared with it.
- Using a unique key per message also stops the loss, but then compaction does nothing at all.

## Run
```bash
python -m unittest -v test_solution.py
```
