# 096 · A write the cluster had acknowledged disappeared after two leader changes

## Problem
A configuration store replicates its log with a home-grown Raft
implementation on 5 servers (S1–S5). Clients get "OK" once the leader marks
their entry committed. A customer changed a setting, got "OK", and an hour
later the old value was back. The audit log showed the write had been
committed and acknowledged, yet no replica had it any more. It happened only
after a burst of leader elections during a rolling restart, which is why it
was rare and hard to reproduce.

## Root cause
**The leader treated "stored on a majority" as "committed" for entries from
earlier terms.** That is only safe for entries of the leader's own term.
The sequence (Figure 8 of the Raft paper), replayed in `solution.py`:

1. S1 leads term 2, appends `x=2` at index 1, reaches only S2, crashes.
2. S5 leads term 3 (votes from S3, S4), appends a different `x=3` at index 1,
   crashes before sending it anywhere.
3. S1 leads term 4, appends `x=4` at index 2, and copies index 1 (`x=2`, term 2)
   to S2 and S3. Now S1, S2, S3, a majority, hold `x=2`. The naive rule
   marks it committed and the client gets "OK".
4. S1 crashes. S5 asks for votes in term 5. Its last entry has term 3, newer
   than the term 2 at the end of S2's and S3's logs, so by Raft's voting rule
   its log is "more up to date" and S2, S3 and S4 vote for it. S5 then sends
   its log to everyone, which replaces `x=2` with `x=3` on all five servers.

Being on a majority did not stop S5: the voting rule compares the *last term*
of each log, and an entry from an old term does not raise that. The
acknowledged write was lost on every replica.

## Solution
`raft_commit_index` is the commit rule from the Raft paper (section 5.4.2):

- The leader advances `commitIndex` to N only if a majority stores index N
  **and the entry at N has the leader's current term**.
- Older entries are never committed by counting replicas. They become
  committed indirectly: once an own-term entry after them is on a majority,
  any future leader must have that entry (it needs a vote from that
  majority, and the voting rule makes them refuse logs that lack it), and a
  log that has it also has everything before it.

In the same scenario: at step 3 the old entry is not acknowledged
(`commit_index` stays 0), and when S5 overwrites it in step 4 no client was
told it succeeded. If S1 instead gets its own `x=4` onto S2 and S3 first,
both `x=2` and `x=4` are committed and acknowledged together, and S5 can no
longer win the term-5 election.

The simulation is deliberately small: servers, logs, terms, explicit
`elect`, `client_write`, `replicate` and `advance_commit` calls, and no
network or timers, so each test reads like the steps above.

## Trade-offs
- A new leader cannot commit leftover entries from earlier terms until it
  commits something of its own. Real implementations append an empty
  "no-op" entry right after winning an election so this happens at once;
  without it, old writes can wait until the next client write.
- The simulation leaves out heartbeats, timeouts, vote persistence, the
  AppendEntries prev-log check and log compaction; it models only what this
  bug needs. Use a well-tested Raft library (etcd raft, hashicorp/raft) in
  production instead of a home-grown one.
- Related problems in this repo: 023 covers split brain via majority
  election, 071 covers unsafe direct membership changes, and 093 snapshot
  catch-up; none of them covers which entries a leader may count as
  committed.

## Run
```bash
python -m unittest -v test_solution.py
```
