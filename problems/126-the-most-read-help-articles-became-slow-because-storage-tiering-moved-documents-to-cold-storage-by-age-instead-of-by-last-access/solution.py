"""Tier documents by how recently they were read, not by how old they are.

A help centre moved every document older than 90 days to a cheaper, slower
storage tier. Age is a poor proxy for use: the most-read articles ("reset
your password") were years old, so they all went cold and nearly every
customer read hit the slow tier, while rarely read new drafts stayed hot.
This module demotes a document only after it has gone unread for
IDLE_DAYS_BEFORE_COLD days, and promotes a cold document back as soon as it
is read PROMOTE_READS times within PROMOTE_WINDOW_DAYS. The gap between the
two rules (hysteresis) stops documents bouncing between tiers every day.
"""
from __future__ import annotations

from dataclasses import dataclass, field

AGE_DAYS_BEFORE_COLD = 90        # the original rule
IDLE_DAYS_BEFORE_COLD = 30       # demote after this many days without a read
PROMOTE_READS = 3                # promote back after this many reads...
PROMOTE_WINDOW_DAYS = 7          # ...within this many days

HOT = "hot"
COLD = "cold"


@dataclass
class Document:
    doc_id: str
    created_day: int
    tier: str = HOT
    read_days: list[int] = field(default_factory=list)

    def last_read_day(self) -> int:
        """Day of the most recent read; a never-read document counts from creation."""
        if self.read_days:
            return self.read_days[-1]
        return self.created_day


def naive_tier(document: Document, today: int) -> str:
    """Original rule: cold once the document is old, however often it is read."""
    if today - document.created_day >= AGE_DAYS_BEFORE_COLD:
        return COLD
    return HOT


def reads_in_window(document: Document, today: int) -> int:
    """How many reads happened in the last PROMOTE_WINDOW_DAYS days, today included."""
    count = 0
    for day in document.read_days:
        if today - day < PROMOTE_WINDOW_DAYS:
            count += 1
    return count


def access_based_tier(document: Document, today: int) -> str:
    """Fixed rule: demote when idle, promote when busy, otherwise stay put."""
    if document.tier == HOT:
        idle_days = today - document.last_read_day()
        if idle_days >= IDLE_DAYS_BEFORE_COLD:
            return COLD
        return HOT
    # A single stray read (a crawler, one search hit) is not enough to promote.
    if reads_in_window(document, today) >= PROMOTE_READS:
        return HOT
    return COLD


@dataclass
class SimulationResult:
    cold_reads: int = 0
    hot_reads: int = 0
    tier_changes: int = 0


def simulate(documents: list[Document], reads_by_day: dict[int, list[str]],
             first_day: int, last_day: int, use_access_rule: bool) -> SimulationResult:
    """Run the nightly tiering job and the day's reads for each day in the range."""
    by_id = {document.doc_id: document for document in documents}
    result = SimulationResult()
    for today in range(first_day, last_day + 1):
        for doc_id in reads_by_day.get(today, []):
            document = by_id[doc_id]
            if document.tier == COLD:
                result.cold_reads += 1
            else:
                result.hot_reads += 1
            document.read_days.append(today)
        # The tiering job runs at the end of each day.
        for document in documents:
            if use_access_rule:
                new_tier = access_based_tier(document, today)
            else:
                new_tier = naive_tier(document, today)
            if new_tier != document.tier:
                result.tier_changes += 1
                document.tier = new_tier
    return result
