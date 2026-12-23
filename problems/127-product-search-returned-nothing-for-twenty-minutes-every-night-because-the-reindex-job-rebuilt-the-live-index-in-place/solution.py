"""Nightly reindex deleted and rebuilt the live search index, so search went empty.

The catalogue job rebuilt the search index every night by deleting the index
the site queries, recreating it and bulk-loading 200,000 products in batches.
For the whole load, searches saw an empty or half-filled index, and a job that
crashed halfway left it half-filled until the next night.

The fix builds each rebuild in a new, versioned index while the old one keeps
serving, checks it, then moves the alias the site queries in one atomic step
(as Elasticsearch/OpenSearch ``_aliases`` actions do), and only then deletes
the old index.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

LIVE_ALIAS = "products"
BATCH_SIZE = 1_000
# A new index smaller than this share of the old one is treated as a bad build.
MIN_SIZE_RATIO = 0.95

# Called after every batch, so tests can see what live searches see meanwhile.
BatchObserver = Callable[[], None]


class RebuildRejected(RuntimeError):
    """The new index failed its checks; the old one stays live."""


@dataclass
class SearchCluster:
    """A minimal search engine: named indexes of product titles, plus aliases."""

    indexes: dict[str, list[str]] = field(default_factory=dict)
    aliases: dict[str, str] = field(default_factory=dict)

    def resolve(self, name: str) -> str:
        return self.aliases.get(name, name)

    def search(self, name: str, word: str) -> list[str]:
        """Titles containing the word in the index the name (or alias) points to."""
        titles = self.indexes.get(self.resolve(name), [])
        return [title for title in titles if word in title.lower()]

    def count(self, name: str) -> int:
        return len(self.indexes.get(self.resolve(name), []))


def load_in_batches(cluster: SearchCluster, index: str, titles: list[str],
                    after_batch: BatchObserver) -> None:
    """Bulk-load titles the way a real bulk API does: one batch at a time."""
    for start in range(0, len(titles), BATCH_SIZE):
        cluster.indexes[index].extend(titles[start:start + BATCH_SIZE])
        after_batch()


def naive_reindex(cluster: SearchCluster, titles: list[str], after_batch: BatchObserver) -> None:
    """Original job: delete the live index, recreate it, load into it."""
    cluster.indexes[LIVE_ALIAS] = []
    load_in_batches(cluster, LIVE_ALIAS, titles, after_batch)


def next_index_name(cluster: SearchCluster) -> str:
    """products_v1, products_v2, ...: never reuse the live index's name."""
    version = 1
    while f"{LIVE_ALIAS}_v{version}" in cluster.indexes:
        version += 1
    return f"{LIVE_ALIAS}_v{version}"


def check_new_index(cluster: SearchCluster, new_index: str, expected_count: int) -> None:
    """Refuse to go live with an incomplete or suspiciously small index."""
    new_count = len(cluster.indexes[new_index])
    if new_count != expected_count:
        raise RebuildRejected(f"{new_index} has {new_count} of {expected_count} documents")
    old_count = cluster.count(LIVE_ALIAS)
    if old_count and new_count < old_count * MIN_SIZE_RATIO:
        raise RebuildRejected(f"{new_index} shrank from {old_count} to {new_count} documents")


def reindex(cluster: SearchCluster, titles: list[str], after_batch: BatchObserver) -> str:
    """Fixed job: build aside, check, swap the alias atomically, then clean up."""
    new_index = next_index_name(cluster)
    cluster.indexes[new_index] = []
    try:
        load_in_batches(cluster, new_index, titles, after_batch)
        check_new_index(cluster, new_index, len(titles))
    except Exception:
        # A failed build is thrown away; searches never saw it.
        del cluster.indexes[new_index]
        raise
    old_index = cluster.resolve(LIVE_ALIAS)
    # One assignment = one atomic alias update; readers see old or new, never neither.
    cluster.aliases[LIVE_ALIAS] = new_index
    if old_index != new_index and old_index in cluster.indexes:
        del cluster.indexes[old_index]
    return new_index
