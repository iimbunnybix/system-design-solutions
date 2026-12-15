# 111 · Opening a busy merchant's wallet took longer every month because each load replayed its whole event history

## Problem
A payments platform stores wallets as **events** ("deposit 500", "withdrawal
200") and calculates the balance from them, which gives a complete audit
history. It worked well for two years. Then the largest merchants began to see
timeouts on payouts, and each month a few more joined them. Adding servers did
not help, and small merchants were never affected.

In the test, a merchant with 200,000 events causes **200,000 event reads on
every load**, so two page views read 400,000 events.

## Root cause
Every load started from an empty wallet and replayed all events. The cost of a
request therefore depended on the wallet's *lifetime* activity, which only ever
grows, and not on what the request needed. It was worst for the customers with
the most business.

## Solution
- `WalletRepository` saves a **snapshot** (the state plus the sequence number of
  the last event in it) once 500 events have collected since the previous one. A
  load starts there and replays only newer events, so it reads at most **499**.
  For the 200,000-event merchant, the second load reads 0.
- **Events stay the truth.** The event is stored first and the snapshot after it.
  If snapshots are lost, the balance is the same, only slower to load once.
- **Snapshots carry a rules version.** When the calculation changes, old
  snapshots would preserve the old result, so a different version is ignored and
  replaced after a full replay.
- `EventStore.append` refuses a sequence number that is already used, so two
  simultaneous requests cannot both build on the same state.

## Trade-offs
- Changing the rules version makes every wallet replay its full history on the
  next load. Rebuild snapshots in the background before the new code goes live.
- A snapshot can hide a calculation bug for a long time. Regularly compare some
  wallets with a full replay.
- The interval balances write work against load time. 500 is a choice for this
  example; measure your own event size and storage.
- Events are still kept forever. Where the domain has natural periods, closing
  the books each year and starting a new stream also limits growth.
- Listing or searching across many wallets needs a separate read model;
  snapshots only speed up loading one wallet.

## Run
```bash
python -m unittest -v test_solution.py
```
