# 098 · Adding one line to the top of a large file re-uploaded the entire file on every save

## Problem
A desktop file-sync product deduplicates uploads: the client splits each
file into chunks, hashes them (SHA-256) and uploads only chunks the server
does not already have. Users syncing large text-like files (logs, CSV
exports, project files) complained that saving after a one-line change
saturated their upload link for minutes, and the storage team saw upload
bandwidth roughly equal to "every edited file, in full" despite the
dedup layer. Metered and mobile-tethered users hit data caps.

In the simulation, a 1 MiB file is uploaded, then one byte is inserted at
offset 100. With the original fixed 4 KiB chunks the client re-sends
**1,048,577 bytes, the whole file**. Inserting 5 bytes at offset 500,000
re-sends **548,869 bytes**, everything after the edit.

## Root cause
**Chunk boundaries were fixed byte offsets** (every 4,096 bytes). An insert
or delete shifts all later bytes, so every later chunk contains different
bytes than before, every hash changes, and dedup finds nothing to reuse.
Fixed chunks only help for in-place overwrites (flipping one byte re-sends
exactly one 4,096-byte chunk), which is not how most files are edited.

## Solution
**Content-defined chunking (CDC)**, as used by rsync-style tools, LBFS,
restic and borg:

- A "gear" rolling hash is updated at every byte: `hash = (hash << 1) +
  GEAR[byte]`, kept to 32 bits. Each byte's contribution shifts out after 32
  steps, so the hash depends only on the last 32 bytes.
- A boundary is placed where the top 12 bits of the hash are zero (on random
  data about 1 in 4,096 positions). The top bits are tested because they
  depend on the most recent 32 bytes; the low bit depends on only the last
  byte.
- `MIN_CHUNK_SIZE` (1 KiB) and `MAX_CHUNK_SIZE` (16 KiB) avoid tiny chunks and
  bound the worst case (e.g. a file of zeros has no natural boundary).
- The gear table is built from a fixed seed, so every client cuts the same
  content at the same places.

After an edit, boundaries move only until the hash window has passed the
edit, then they fall on the same content as before. Measured on the 1 MiB
file (214 chunks, average 4,899 bytes, 3 cut at the 16 KiB maximum):

| Edit | Fixed 4 KiB | Content-defined |
|---|---|---|
| Insert 1 byte at offset 100 | 1,048,577 B | **1,039 B** |
| Insert 5 bytes at offset 500,000 | 548,869 B | **14,335 B** |
| Flip 1 byte at offset 500,000 | 4,096 B | 14,330 B |

## Trade-offs
- In-place edits can cost more than with fixed chunks (last row), because
  CDC chunks vary in size and the edited one may be large. Lowering the
  maximum or the average size helps, at the cost of more chunks.
- Smaller average chunks mean better dedup but more metadata: more digests
  per file manifest and more index entries on the server.
- The pure-Python loop runs at roughly 1 MiB per few tenths of a second;
  production chunkers (FastCDC in Rust/C) do GB/s and use "normalized
  chunking" (two masks) to tighten the size distribution.
- Compressed or encrypted files change completely after any edit, so no
  chunking scheme can dedup them; compress or encrypt *per chunk* instead.
- For one-to-one sync where the server already has the old file, rsync's
  rolling-checksum delta is an alternative that needs no chunk store.

## Run
```bash
python -m unittest -v test_solution.py
```
