"""Content-defined chunking so a small edit re-uploads only a few chunks.

A file-sync client split files into fixed 4 KiB chunks, hashed each chunk and
uploaded only chunks the server did not have yet. That works for in-place
edits, but inserting a single byte near the start of a file shifts every
later byte, so every later chunk boundary falls on different content, every
chunk hash changes, and the whole file is uploaded again.

The fix chooses chunk boundaries from the content itself: a rolling hash over
the last few bytes is computed at every position, and a boundary is placed
where that hash matches a bit pattern. After an insert, boundaries move only
near the edit and then "snap back" onto the same content as before, so the
remaining chunks keep their hashes and are not uploaded again.
"""
from __future__ import annotations

import hashlib
import random
from typing import Callable

FIXED_CHUNK_SIZE = 4_096

MIN_CHUNK_SIZE = 1_024       # never cut before this: avoids tiny chunks
MAX_CHUNK_SIZE = 16_384      # always cut by this: bounds worst-case chunk size
# A boundary is where the top 12 bits of the hash are zero: 1 in 4,096 positions.
BOUNDARY_MASK = 0xFFF0_0000
HASH_BITS_MASK = 0xFFFF_FFFF
GEAR_TABLE_SEED = 20_240_601  # fixed so every client cuts files identically

Chunker = Callable[[bytes], list[bytes]]


def build_gear_table(seed: int = GEAR_TABLE_SEED) -> list[int]:
    """One fixed random 32-bit number per possible byte value."""
    rng = random.Random(seed)
    return [rng.getrandbits(32) for _ in range(256)]


GEAR_TABLE = build_gear_table()


def naive_fixed_size_chunks(data: bytes) -> list[bytes]:
    """Original: cut every FIXED_CHUNK_SIZE bytes, regardless of content."""
    chunks = []
    for start in range(0, len(data), FIXED_CHUNK_SIZE):
        chunks.append(data[start:start + FIXED_CHUNK_SIZE])
    return chunks


def find_chunk_end(data: bytes, start: int) -> int:
    """Return where the chunk starting at ``start`` should end (exclusive).

    Uses a "gear" rolling hash: each step shifts the hash left by one bit and
    adds a value for the new byte. After 32 steps a byte's contribution has
    shifted out of the 32-bit hash, so the hash depends only on the last 32
    bytes. That is what makes boundaries re-synchronise after an edit.
    """
    limit = min(len(data), start + MAX_CHUNK_SIZE)
    rolling_hash = 0
    position = start
    while position < limit:
        rolling_hash = ((rolling_hash << 1) + GEAR_TABLE[data[position]]) & HASH_BITS_MASK
        position += 1
        long_enough = position - start >= MIN_CHUNK_SIZE
        # The top bits depend on the most bytes, so test those, not the low bits.
        if long_enough and rolling_hash & BOUNDARY_MASK == 0:
            return position
    return limit


def content_defined_chunks(data: bytes) -> list[bytes]:
    """Fix: cut where the content says to, between MIN and MAX chunk size."""
    chunks = []
    start = 0
    while start < len(data):
        end = find_chunk_end(data, start)
        chunks.append(data[start:end])
        start = end
    return chunks


def chunk_digest(chunk: bytes) -> str:
    """Content address of a chunk; equal content means equal digest."""
    return hashlib.sha256(chunk).hexdigest()


class ChunkStore:
    """Server side: keeps each distinct chunk once, keyed by its digest."""

    def __init__(self) -> None:
        self.chunks: dict[str, bytes] = {}

    def upload_file(self, data: bytes, chunker: Chunker) -> int:
        """Store a file version; return how many bytes had to be sent."""
        bytes_sent = 0
        for chunk in chunker(data):
            digest = chunk_digest(chunk)
            if digest not in self.chunks:
                self.chunks[digest] = chunk
                bytes_sent += len(chunk)
        return bytes_sent

    def manifest(self, data: bytes, chunker: Chunker) -> list[str]:
        """The ordered digests that describe a file version."""
        return [chunk_digest(chunk) for chunk in chunker(data)]

    def rebuild(self, manifest: list[str]) -> bytes:
        """Reassemble a file from its manifest (what a download does)."""
        return b"".join(self.chunks[digest] for digest in manifest)


def random_file(size: int, seed: int) -> bytes:
    """Deterministic incompressible test content."""
    return random.Random(seed).randbytes(size)


def insert_bytes(data: bytes, offset: int, inserted: bytes) -> bytes:
    """Return a copy of ``data`` with ``inserted`` placed at ``offset``."""
    return data[:offset] + inserted + data[offset:]


def bytes_resent_after_edit(original: bytes, edited: bytes, chunker: Chunker) -> int:
    """Upload ``original``, then ``edited``; return bytes sent for the edit."""
    store = ChunkStore()
    store.upload_file(original, chunker)
    return store.upload_file(edited, chunker)
