# 120 · Second identical wallet top-up vanished because the queue deduplicated messages by content hash

## Problem
A mobile wallet lets users top up their balance from a card. The card is charged by the
payments service, which then publishes a "credit wallet" message to a queue; the wallet
service consumes it and adds the money. Producers retry sends on timeouts, so the team added a
dedup step: any message whose body hash was seen in the last 5 minutes is dropped.

Support then started getting a steady trickle of tickets: "I topped up €20 twice and my
balance only went up once." The card statements showed two charges. Every case was two top-ups
of the **same amount** to the **same wallet** within a few minutes, which is common when a
user tops up, spends, and tops up again. Finance had to credit the missing amounts by hand.

In the tests, two genuine €20 top-ups 40 seconds apart leave the wallet at **€20**. The same
message after the 5-minute window is credited again, which shows the dedup was matching
content, not actions.

## Root cause
"Same bytes" was used as a stand-in for "same action". It is true for a retry, but two
different actions can also produce identical bytes, because a top-up message contains only
the wallet and the amount. The dedup could not tell "the producer sent this again" from "the
user did this again", so it dropped real money movements. Nothing in the message identified
the action itself.

## Solution
- **The producer gives each user action an idempotency key** (a UUID in production) when the
  action is created, before the first send attempt, and resends the exact same message,
  key included, on every retry.
- **The consumer deduplicates on the key only.** Two top-ups with identical bodies have
  different keys and are both credited (€40). Three sends of one top-up share a key and are
  credited once (€20).
- **A message with no key is rejected**, not hashed: falling back to content would bring the
  bug back, and treating it as unique could double-credit a retry.

## Trade-offs
- The key must be created outside the retry loop. If a producer creates a new key per attempt,
  retries look like new actions and are applied twice (problem 081); a test for the
  producer's retry path is the guard.
- The dedup window must be longer than the longest possible retry or replay delay, or a late
  retry is applied again (see problem 069). For money, store applied keys durably with the
  ledger entry instead of in a time-limited cache, and write both in one transaction, so a
  crash between "mark seen" and "credit" cannot lose or duplicate a credit.
- The in-memory `DedupWindow` here never forgets keys; a real one expires them after the
  window to bound memory.
- If the key comes from the client app (for example per tap of "Top up"), a double-tap
  within the app is also deduplicated, which is usually what users want.

## Run
```bash
python -m unittest -v test_solution.py
```
