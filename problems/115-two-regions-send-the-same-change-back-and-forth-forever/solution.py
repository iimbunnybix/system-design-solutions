"""Copy changes between two regions without sending them back forever.

Two regions of a shop both accept writes and copy every change to each other.
The copy process forwarded every change it saw in its database, including the
ones that had just arrived from the other region. One edit travelled back and
forth without end, and two edits at the same time made the value flip forever.
This version forwards only changes that were made in its own region, and
orders the changes so that both regions keep the same one.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class Change:
    key: str
    value: str
    # Grows with every edit of a key, so a newer edit has a higher number.
    version: int
    # Region in which a user made this edit. It never changes while copying.
    origin: str


class NaiveRegion:
    """Original version: every change in the database is copied to the other region."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.data: dict[str, Change] = {}
        self.outbox: deque[Change] = deque()

    def write(self, key: str, value: str) -> None:
        """A user edits a value in this region."""
        current = self.data.get(key)
        next_version = 1 if current is None else current.version + 1
        self._save(Change(key, value, next_version, self.name))

    def receive(self, change: Change) -> None:
        """A change arrives from the other region. It is saved like a user's edit: the bug."""
        self._save(change)

    def _save(self, change: Change) -> None:
        """Store a change and put it in the outbox for the other region."""
        self.data[change.key] = change
        self.outbox.append(change)

    def value_of(self, key: str) -> str:
        """The value users of this region see."""
        return self.data[key].value


def is_newer(incoming: Change, current: Change) -> bool:
    """Decide between two edits in the same way in every region.

    The higher version wins. Two edits at the same time have the same version,
    so the region name breaks the tie. Which name wins does not matter, only
    that both regions pick the same one.
    """
    return (incoming.version, incoming.origin) > (current.version, current.origin)


class Region(NaiveRegion):
    """Fixed version: received changes are stored, but never forwarded."""

    def receive(self, change: Change) -> None:
        """Store a change from the other region if it is newer than ours."""
        current = self.data.get(change.key)
        if current is None or is_newer(change, current):
            # Not put in the outbox: the region where it was made already has it.
            self.data[change.key] = change


def exchange_changes(first: NaiveRegion, second: NaiveRegion) -> int:
    """One round of copying in both directions; returns the number of messages sent."""
    from_first = list(first.outbox)
    from_second = list(second.outbox)
    first.outbox.clear()
    second.outbox.clear()
    for change in from_first:
        second.receive(change)
    for change in from_second:
        first.receive(change)
    return len(from_first) + len(from_second)


def run_rounds(first: NaiveRegion, second: NaiveRegion, rounds: int) -> int:
    """Copy for a number of rounds and return the total number of messages."""
    messages = 0
    for _ in range(rounds):
        messages += exchange_changes(first, second)
    return messages
