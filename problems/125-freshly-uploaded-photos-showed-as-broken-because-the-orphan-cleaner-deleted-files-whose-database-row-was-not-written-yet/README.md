# 125 · Freshly uploaded photos showed as broken because the orphan cleaner deleted files whose database row was not written yet

## Problem
A property-listing site stores photos in object storage and keeps one database row per photo
that points at the stored file. An upload happens in two steps: the file is written to
storage, then thumbnails are generated and the row is inserted, which takes from a few seconds
to a couple of minutes.

Storage costs were growing because abandoned uploads left files that no row pointed at. A
nightly job was added, then made hourly, that deleted every stored file not referenced by a
row. Soon agents started reporting listings with broken images: the photo appeared in the
listing editor and then showed a broken-image icon. Only some uploads were affected,
always the ones that were in progress at the top of the hour.

## Root cause
The cleaner treated "no row points at this file" as "this file is garbage". For an upload in
progress that is true for a while: the file exists, but its row has not been committed yet.
When the cleaner ran inside that window it deleted the file, and a few seconds later the
upload committed a row pointing at a file that no longer existed. The commit step trusted that
its own file was still there.

The cleaner compared two systems (storage and database) that are not updated atomically, so
"unreferenced" is only meaningful for files that are old enough to have finished their upload.

## Solution
- **Grace period.** `collect_garbage` deletes a blob only if it is unreferenced **and** older
  than `GRACE_PERIOD_SECONDS` (one hour, far longer than the 10-minute upload timeout). Uploads
  in flight are always younger than that, so they are skipped.
- **The commit checks its blob.** `finish_upload` refuses to save the row if the blob is gone
  and raises `BlobMissing`, so a pathological upload that takes longer than the grace period
  becomes a retry for the client instead of a broken photo.
- Abandoned uploads are still cleaned up, one grace period later.

## Trade-offs
- Orphans live up to one grace period plus the cleaner interval longer; that costs a little
  storage and is almost always acceptable.
- The grace period depends on the longest upload. Enforce an upload timeout so the assumption
  holds, and alert if commits ever fail with `BlobMissing`.
- The check in `finish_upload` is not atomic with the cleaner. If you need a hard guarantee,
  record an "upload started" row (with an expiry) **before** writing the blob and have the
  cleaner skip blobs with a live intent; or write uploads under a temporary prefix and move
  them into place on commit, so the cleaner only ever scans the committed prefix.
- If blobs are shared by content hash (deduplication), a new row can start referencing an old
  orphan at any time. Then age alone is not enough: the commit must "touch" the blob (refresh
  its timestamp) or use reference counts updated in the same transaction as the row.
- Object-storage lifecycle rules ("delete objects under `tmp/` after 1 day") implement the
  temporary-prefix approach without running your own cleaner.

## Run
```bash
python -m unittest -v test_solution.py
```
