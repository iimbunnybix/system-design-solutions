# 146 · An accidental DELETE was copied to every replica within seconds, and there was nothing to restore from

## Problem
A subscription business keeps its customer table on one primary database and
two replicas in other zones. The replicas apply each change within about a
second, and the runbook called them "our backup". A schema migration ran
`DELETE FROM customers` with a missing `WHERE` clause. Both replicas deleted
the same rows a moment later. The last offsite dump was a manual export from
months ago, so the team spent two days rebuilding accounts from payment
provider records and emails, and customers could not log in meanwhile.

In the tests 100 customers sign up one per minute, then the bad transaction
deletes them all. One second later **both replicas have 0 rows**.

## Root cause
Replication was treated as backup. A replica protects against losing a
machine: it copies *every* change as fast as it can, including the wrong
ones. It cannot protect against a bad write, a buggy migration or a
compromised admin account, because those are valid changes from the
database's point of view. Nothing kept a version of the data from *before*
the mistake.

## Solution
Two independent ways back in time:

1. **Delayed replica** (`Replica(lag_seconds=3600)`): applies a log entry
   only once it is an hour old. When someone notices the DELETE ten minutes
   later, they `pause()` it: it holds the 51 signups from the first 50
   minutes and none of the deletes. `roll_forward_until` then applies the
   remaining good changes and stops right before the bad transaction, giving
   all **100 rows** back, ready to promote or copy from.
2. **Point-in-time recovery** (`restore_before_transaction`): a snapshot plus
   the retained change log (7 days) rebuilds the table as it was just before
   any transaction, with all 100 rows. It checks that the log still reaches
   back to the snapshot and fails loudly if retention has dropped the entries
   it needs, instead of restoring silently with a gap.
   `changes_after_transaction` lists the good writes made after the mistake
   (the late signup in the test) so they can be reviewed and re-applied.

## Trade-offs
- A delayed replica only helps if the mistake is spotted within its delay;
  that is why point-in-time recovery from the log is still needed. A longer
  delay gives more time but makes promoting it slower (more log to apply).
- Keeping snapshots and a week of log costs storage, and the log must be kept
  somewhere the same admin credentials cannot delete (separate account,
  object lock), or a compromised account wipes backups too.
- Changes made after the bad transaction cannot be replayed blindly; some
  depend on the deleted rows. They need a review, which is why they are only
  listed here.
- Restores must be rehearsed: an untested backup is a hope, not a backup.
- Prevention helps too: migrations reviewed and run in a transaction with a
  row-count check, and no `DELETE` without `WHERE` in production tooling.

## Run
```bash
python -m unittest -v test_solution.py
```
