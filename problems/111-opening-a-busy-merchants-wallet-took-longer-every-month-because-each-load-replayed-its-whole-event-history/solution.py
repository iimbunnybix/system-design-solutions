"""Load an event-sourced wallet quickly, however long its history is.

A wallet service stores only events (deposits and withdrawals) and rebuilt the
balance by replaying all of them on every load. Busy merchants collect
hundreds of thousands of events, so their requests became slower every month.
Here the service saves a snapshot of the state every 500 events and replays
only the events after it. A snapshot is a shortcut, never the truth: if it is
missing or was made by old code, the full history is replayed instead.
"""
from __future__ import annotations

from dataclasses import dataclass, field

SNAPSHOT_INTERVAL = 500
# Increase this whenever apply_event or WalletState changes, so that
# snapshots calculated by the old rules are ignored.
STATE_RULES_VERSION = 1


@dataclass(frozen=True)
class Event:
    sequence: int  # 1, 2, 3, ... within one wallet, without gaps
    kind: str      # "deposit" or "withdrawal"
    amount_cents: int


@dataclass(frozen=True)
class WalletState:
    balance_cents: int = 0
    last_sequence: int = 0  # the last event already included in the balance


@dataclass(frozen=True)
class Snapshot:
    state: WalletState
    rules_version: int


class ConcurrentAppend(Exception):
    """Another request appended first; reload the wallet and try again."""


def apply_event(state: WalletState, event: Event) -> WalletState:
    """Return the state after one more event."""
    if event.kind == "deposit":
        balance = state.balance_cents + event.amount_cents
    elif event.kind == "withdrawal":
        balance = state.balance_cents - event.amount_cents
    else:
        raise ValueError(f"unknown event kind: {event.kind}")
    return WalletState(balance, event.sequence)


@dataclass
class EventStore:
    """Append-only event log per wallet; counts reads to show the cost of a load."""
    events: dict[str, list[Event]] = field(default_factory=dict)
    events_read: int = 0

    def append(self, wallet_id: str, event: Event) -> None:
        """Add an event, refusing a sequence number that is already taken."""
        history = self.events.setdefault(wallet_id, [])
        if event.sequence != len(history) + 1:
            raise ConcurrentAppend(f"expected sequence {len(history) + 1}, got {event.sequence}")
        history.append(event)

    def read_after(self, wallet_id: str, sequence: int) -> list[Event]:
        """SQL: WHERE wallet_id = ? AND sequence > ? ORDER BY sequence"""
        # Event number N is stored at index N - 1, so this slice starts at sequence + 1.
        found = self.events.get(wallet_id, [])[sequence:]
        self.events_read += len(found)
        return found


def naive_load(store: EventStore, wallet_id: str) -> WalletState:
    """Original load: replay every event since the wallet was opened."""
    state = WalletState()
    for event in store.read_after(wallet_id, 0):
        state = apply_event(state, event)
    return state


@dataclass
class WalletRepository:
    """Loads and changes wallets, using snapshots to keep replays short."""
    store: EventStore
    snapshots: dict[str, Snapshot] = field(default_factory=dict)

    def _starting_state(self, wallet_id: str) -> WalletState:
        """The saved state, or an empty wallet if no usable snapshot exists."""
        snapshot = self.snapshots.get(wallet_id)
        if snapshot is None or snapshot.rules_version != STATE_RULES_VERSION:
            return WalletState()
        return snapshot.state

    def load(self, wallet_id: str) -> WalletState:
        """Start from the snapshot and replay only the events that came after it."""
        starting_state = self._starting_state(wallet_id)
        state = starting_state
        for event in self.store.read_after(wallet_id, starting_state.last_sequence):
            state = apply_event(state, event)
        # Saving here as well as after an append repairs lost or outdated snapshots.
        self._save_snapshot_if_due(wallet_id, state, starting_state.last_sequence)
        return state

    def record(self, wallet_id: str, kind: str, amount_cents: int) -> WalletState:
        """Append one event to the wallet and return the new state."""
        state = self.load(wallet_id)
        event = Event(state.last_sequence + 1, kind, amount_cents)
        new_state = apply_event(state, event)
        # The event is the truth, so it is stored before any snapshot that includes it.
        self.store.append(wallet_id, event)
        saved_sequence = self._starting_state(wallet_id).last_sequence
        self._save_snapshot_if_due(wallet_id, new_state, saved_sequence)
        return new_state

    def _save_snapshot_if_due(self, wallet_id: str, state: WalletState,
                              saved_sequence: int) -> None:
        """Save a snapshot once enough events have collected since the last one."""
        if state.last_sequence - saved_sequence >= SNAPSHOT_INTERVAL:
            self.snapshots[wallet_id] = Snapshot(state, STATE_RULES_VERSION)
