"""Garbage-collect orphaned blobs without deleting uploads that are still in flight.

Photo uploads write the file to object storage first and insert the database
row that references it later, after thumbnails are made (up to a few
minutes). A cleanup job deleted every stored file that no row referenced.
When it ran between the two steps, it deleted brand-new uploads, and their
rows, written moments later, pointed at nothing. This module only deletes
unreferenced blobs older than a grace period that is longer than any upload
can take, and the upload's final step checks that its blob still exists, so
a late commit fails loudly (and the client re-uploads) instead of saving a
broken photo.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# Longest time from blob written to row committed, including retries: uploads
# time out after 10 minutes, so an hour leaves a wide margin.
GRACE_PERIOD_SECONDS = 60 * 60


class BlobMissing(Exception):
    """The blob was deleted before the upload was committed; the client must retry."""


@dataclass
class BlobStore:
    """Object storage: blob name -> time it was written."""
    written_at: dict[str, float] = field(default_factory=dict)

    def put(self, name: str, now: float) -> None:
        self.written_at[name] = now

    def exists(self, name: str) -> bool:
        return name in self.written_at

    def delete(self, name: str) -> None:
        del self.written_at[name]


@dataclass
class PhotoDatabase:
    """Committed photo rows: photo id -> blob name."""
    rows: dict[str, str] = field(default_factory=dict)

    def referenced_blobs(self) -> set[str]:
        return set(self.rows.values())


def naive_collect_garbage(store: BlobStore, database: PhotoDatabase) -> list[str]:
    """Original cleaner: delete every blob that no committed row points at."""
    referenced = database.referenced_blobs()
    deleted = []
    for name in sorted(store.written_at):
        if name not in referenced:
            store.delete(name)
            deleted.append(name)
    return deleted


def naive_finish_upload(database: PhotoDatabase, photo_id: str, blob_name: str) -> None:
    """Original commit step: saves the row without checking the blob."""
    database.rows[photo_id] = blob_name


def collect_garbage(store: BlobStore, database: PhotoDatabase, now: float) -> list[str]:
    """Delete blobs that are unreferenced AND older than the grace period."""
    # The reference list is a snapshot. A row committed after it was read
    # points at a blob younger than the grace period, which is skipped below.
    referenced = database.referenced_blobs()
    deleted = []
    for name in sorted(store.written_at):
        if name in referenced:
            continue
        age = now - store.written_at[name]
        if age < GRACE_PERIOD_SECONDS:
            # Probably an upload whose row is not committed yet.
            continue
        store.delete(name)
        deleted.append(name)
    return deleted


def finish_upload(store: BlobStore, database: PhotoDatabase,
                  photo_id: str, blob_name: str) -> None:
    """Commit the row only if the blob is still there.

    In a real system this check and the insert are not atomic with the
    cleaner, which is why the grace period, not this check, is the main
    protection; the check turns the rare late commit into a retry.
    """
    if not store.exists(blob_name):
        raise BlobMissing(f"{blob_name} was removed before the upload finished")
    database.rows[photo_id] = blob_name
