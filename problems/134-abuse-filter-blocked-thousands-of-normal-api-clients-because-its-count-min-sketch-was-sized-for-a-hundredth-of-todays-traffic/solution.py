"""Size a count-min sketch from its error bound, so normal clients are not "heavy".

The API gateway flags clients that send more than 1,000 requests a minute,
counting with a count-min sketch to save memory. The sketch (64 counters x 2
rows) was sized years ago for about a hundred clients. A count-min sketch never
under-counts but adds every other key that shares a counter, and that
collision noise grows with total traffic divided by width. At today's traffic
every counter held thousands, so every client looked like an abuser. This
module derives width and depth from the traffic and the error you can accept,
and uses conservative updates to reduce over-counting further.
"""
from __future__ import annotations

import hashlib
import math

HEAVY_HITTER_THRESHOLD = 1000      # requests per minute per client


def sketch_dimensions(expected_total: int, max_overcount: int,
                      failure_probability: float) -> tuple[int, int]:
    """Return (width, depth) for the standard count-min guarantee.

    With width = ceil(e * N / max_overcount) and depth = ceil(ln(1 / delta)),
    an estimate exceeds the true count by more than ``max_overcount`` with
    probability at most delta, for a stream of N total increments.
    """
    if expected_total < 1 or max_overcount < 1 or not 0 < failure_probability < 1:
        raise ValueError("need expected_total >= 1, max_overcount >= 1, 0 < delta < 1")
    width = math.ceil(math.e * expected_total / max_overcount)
    depth = math.ceil(math.log(1 / failure_probability))
    return width, depth


class CountMinSketch:
    """Approximate counter: estimates are never too low, sometimes too high."""

    def __init__(self, width: int, depth: int, conservative: bool = False) -> None:
        if width < 1 or depth < 1:
            raise ValueError("width and depth must be at least 1")
        self.width = width
        self.depth = depth
        self.conservative = conservative
        self.rows = [[0] * width for _ in range(depth)]

    def column(self, key: str, row: int) -> int:
        """Pick this key's counter in one row with a row-specific hash.

        hashlib is used instead of hash(): Python salts hash() per process,
        and every gateway node must map a client to the same counters.
        """
        digest = hashlib.blake2b(key.encode(), digest_size=8, salt=row.to_bytes(8, "big"))
        return int.from_bytes(digest.digest(), "big") % self.width

    def add(self, key: str, amount: int = 1) -> None:
        """Count ``amount`` more requests for ``key``."""
        columns = [self.column(key, row) for row in range(self.depth)]
        if not self.conservative:
            for row, column in enumerate(columns):
                self.rows[row][column] += amount
            return
        # Conservative update: raise each counter only as far as the new
        # estimate requires. Counters already inflated by other keys are left
        # alone, which reduces over-counting without ever under-counting.
        new_estimate = self.estimate_from(columns) + amount
        for row, column in enumerate(columns):
            self.rows[row][column] = max(self.rows[row][column], new_estimate)

    def estimate_from(self, columns: list[int]) -> int:
        """The smallest of the key's counters: the least-polluted one."""
        return min(self.rows[row][column] for row, column in enumerate(columns))

    def estimate(self, key: str) -> int:
        return self.estimate_from([self.column(key, row) for row in range(self.depth)])


def flag_heavy_hitters(sketch: CountMinSketch, clients: list[str],
                       threshold: int = HEAVY_HITTER_THRESHOLD) -> set[str]:
    """Clients whose estimated request count exceeds the threshold."""
    flagged = set()
    for client in clients:
        if sketch.estimate(client) > threshold:
            flagged.add(client)
    return flagged


def naive_sketch() -> CountMinSketch:
    """Original configuration, chosen when the API had about a hundred clients."""
    return CountMinSketch(width=64, depth=2)


def sized_sketch(expected_total: int) -> CountMinSketch:
    """Fixed configuration: at most 100 requests over-counted, 1-in-1000 chance."""
    width, depth = sketch_dimensions(expected_total, max_overcount=100,
                                     failure_probability=0.001)
    return CountMinSketch(width, depth, conservative=True)
