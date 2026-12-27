"""Use time-ordered IDs (UUIDv7) so inserts hit the same index pages.

The order service switched its primary keys to random UUIDv4 so that IDs
could be generated on any node. A B-tree index keeps keys sorted, so a random
key belongs on a random leaf page: once the index is bigger than the memory
cache, almost every insert has to read a page from disk, and pages split in
the middle and stay about 70% full. Insert latency grew with the table.

UUIDv7 puts a millisecond timestamp in the high bits, so new keys are always
larger than old ones and land on the right-most leaf page, which stays in
memory. They are still unique without coordination (74 random bits). This
module simulates a B-tree's leaf level with an LRU page cache to show both.
"""
from __future__ import annotations

import bisect
import random
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field

KEYS_PER_LEAF_PAGE = 100
CACHED_PAGES = 50
UUID7_RANDOM_BITS = 74  # 12 bits rand_a + 62 bits rand_b


def random_uuid4(rng: random.Random) -> uuid.UUID:
    """A version-4 UUID from a seeded generator (uuid.uuid4 cannot be seeded)."""
    return uuid.UUID(int=rng.getrandbits(128), version=4)


class Uuid7Generator:
    """Version-7 UUIDs (RFC 9562): 48-bit Unix milliseconds, then 74 random bits.

    Within one millisecond the random part is incremented instead of redrawn
    (RFC 9562 "monotonic random"), so IDs from one generator always increase.
    """

    def __init__(self, rng: random.Random) -> None:
        self.rng = rng
        self.last_ms = -1
        self.last_random = 0

    def next_id(self, unix_ms: int) -> uuid.UUID:
        if unix_ms > self.last_ms:
            # Draw only 73 bits so a millisecond has room to count upwards.
            self.last_random = self.rng.getrandbits(UUID7_RANDOM_BITS - 1)
            self.last_ms = unix_ms
        else:
            self.last_random += 1
        return build_uuid7(self.last_ms, self.last_random)


def build_uuid7(unix_ms: int, random_bits: int) -> uuid.UUID:
    """Lay out the fields: unix_ms(48) | version(4) | rand_a(12) | variant(2) | rand_b(62)."""
    rand_a = random_bits >> 62
    rand_b = random_bits & ((1 << 62) - 1)
    value = (unix_ms << 80) | (0x7 << 76) | (rand_a << 64) | (0b10 << 62) | rand_b
    return uuid.UUID(int=value)


@dataclass
class LeafPage:
    page_id: int
    keys: list[int] = field(default_factory=list)


class BTreeLeafLevel:
    """Sorted leaf pages plus an LRU cache that counts disk reads."""

    def __init__(self) -> None:
        self.pages: list[LeafPage] = [LeafPage(0)]
        self.first_keys: list[int] = [0]
        self.cache: OrderedDict[int, None] = OrderedDict()
        self.disk_reads = 0
        self.next_page_id = 1

    def touch(self, page: LeafPage) -> None:
        """Access a page through the cache; a miss is a disk read."""
        if page.page_id in self.cache:
            self.cache.move_to_end(page.page_id)
            return
        self.disk_reads += 1
        self._add_to_cache(page)

    def _add_to_cache(self, page: LeafPage) -> None:
        """Keep the page in memory, evicting the least recently used one."""
        self.cache[page.page_id] = None
        if len(self.cache) > CACHED_PAGES:
            self.cache.popitem(last=False)

    def insert(self, key: int) -> None:
        """Put the key on the leaf page that covers it, splitting a full page."""
        position = bisect.bisect_right(self.first_keys, key) - 1
        page = self.pages[position]
        self.touch(page)
        if len(page.keys) >= KEYS_PER_LEAF_PAGE:
            page = self._split(position, key)
        bisect.insort(page.keys, key)

    def _split(self, position: int, key: int) -> LeafPage:
        """Split a full page and return the page the new key belongs on."""
        page = self.pages[position]
        is_rightmost_append = position == len(self.pages) - 1 and key > page.keys[-1]
        # Like real databases, an append at the end starts a fresh page and
        # leaves the old one 100% full; anything else splits the page in half.
        middle = len(page.keys) if is_rightmost_append else len(page.keys) // 2
        new_page = LeafPage(self.next_page_id, page.keys[middle:])
        self.next_page_id += 1
        del page.keys[middle:]
        split_key = key if is_rightmost_append else new_page.keys[0]
        self.pages.insert(position + 1, new_page)
        self.first_keys.insert(position + 1, split_key)
        # A brand-new page is created in memory, so it costs no disk read.
        self._add_to_cache(new_page)
        return new_page if key >= split_key else page

    def average_fill(self) -> float:
        """How full the leaf pages are on average (1.0 = every slot used)."""
        used = sum(len(page.keys) for page in self.pages)
        return used / (len(self.pages) * KEYS_PER_LEAF_PAGE)


@dataclass(frozen=True)
class InsertReport:
    recent_disk_reads_per_1000_inserts: float
    leaf_pages: int
    average_fill: float


# The cost of an insert "today" is measured over the last quarter of inserts.
RECENT_FRACTION = 0.25


def insert_all(keys: list[uuid.UUID]) -> InsertReport:
    """Insert the keys in arrival order and report the current cost per insert."""
    index = BTreeLeafLevel()
    recent_start = int(len(keys) * (1 - RECENT_FRACTION))
    reads_before_recent = 0
    for position, key in enumerate(keys):
        if position == recent_start:
            reads_before_recent = index.disk_reads
        index.insert(key.int)
    recent_reads = index.disk_reads - reads_before_recent
    recent_inserts = len(keys) - recent_start
    return InsertReport(1000 * recent_reads / recent_inserts, len(index.pages),
                        index.average_fill())


def naive_order_ids(count: int, seed: int) -> list[uuid.UUID]:
    """Original ID scheme: random UUIDv4 for every new order."""
    rng = random.Random(seed)
    return [random_uuid4(rng) for _ in range(count)]


def time_ordered_order_ids(count: int, seed: int, start_ms: int,
                           orders_per_ms: int = 2) -> list[uuid.UUID]:
    """Fixed ID scheme: UUIDv7 as orders arrive, a couple per millisecond."""
    generator = Uuid7Generator(random.Random(seed))
    ids = []
    for index in range(count):
        ids.append(generator.next_id(start_ms + index // orders_per_ms))
    return ids
