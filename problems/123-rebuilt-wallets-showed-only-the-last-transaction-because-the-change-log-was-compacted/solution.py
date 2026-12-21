"""After a rebuild, each wallet's balance equalled its last transaction.

A wallet service published every deposit and payment to a log topic with the
wallet ID as key, and rebuilt balances by adding up the topic. The topic was
"compacted": the log keeps only the newest message per key. That is right for
messages that carry the whole current value, and wrong for messages that carry
a change. This version writes the changes to a topic that keeps every message
and the resulting balance to a compacted topic, and refuses the wrong mix.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Cleanup(Enum):
    """How a topic gets rid of old messages."""

    KEEP_ALL = "keep all"
    COMPACT = "keep only the newest message per key"


class Meaning(Enum):
    """What the number in a message means."""

    CHANGE = "amount to add"
    CURRENT_VALUE = "complete balance"


@dataclass(frozen=True)
class Message:
    """One message in a topic; amounts are in cents."""

    wallet_id: str
    cents: int


class WrongCleanupPolicy(ValueError):
    """The topic's clean-up would destroy information the readers need."""


class Topic:
    """An append-only log with a clean-up policy."""

    def __init__(self, cleanup: Cleanup) -> None:
        self.cleanup = cleanup
        self.messages: list[Message] = []

    def append(self, message: Message) -> None:
        """Add a message at the end."""
        self.messages.append(message)

    def run_cleanup(self) -> None:
        """What the log server does in the background from time to time."""
        if self.cleanup is Cleanup.KEEP_ALL:
            return
        newest_position = {}
        for position, message in enumerate(self.messages):
            newest_position[message.wallet_id] = position
        kept = []
        for position, message in enumerate(self.messages):
            if newest_position[message.wallet_id] == position:
                kept.append(message)
        self.messages = kept


def rebuild_from_changes(topic: Topic) -> dict[str, int]:
    """Add up all changes per wallet. Needs every message ever written."""
    balances: dict[str, int] = {}
    for message in topic.messages:
        balances[message.wallet_id] = balances.get(message.wallet_id, 0) + message.cents
    return balances


def rebuild_from_current_values(topic: Topic) -> dict[str, int]:
    """Take the newest balance per wallet. Older messages do not matter."""
    balances: dict[str, int] = {}
    for message in topic.messages:
        balances[message.wallet_id] = message.cents
    return balances


class NaiveWalletWriter:
    """Original: changes go into a compacted topic."""

    def __init__(self) -> None:
        self.topic = Topic(Cleanup.COMPACT)

    def record(self, wallet_id: str, change_cents: int) -> None:
        """Publish one deposit (positive) or payment (negative)."""
        self.topic.append(Message(wallet_id, change_cents))


def check_topic(topic: Topic, meaning: Meaning) -> None:
    """Refuse to publish changes into a topic that will delete them."""
    if meaning is Meaning.CHANGE and topic.cleanup is Cleanup.COMPACT:
        raise WrongCleanupPolicy("changes need a topic that keeps every message")


class WalletWriter:
    """Fixed: full history in one topic, current balances in another."""

    def __init__(self, history: Topic, balances: Topic) -> None:
        # Checked at start-up, before the first message can be lost.
        check_topic(history, Meaning.CHANGE)
        check_topic(balances, Meaning.CURRENT_VALUE)
        self.history = history
        self.balances = balances
        self._current = rebuild_from_current_values(balances)

    def record(self, wallet_id: str, change_cents: int) -> None:
        """Publish the change and the balance that results from it."""
        new_balance = self._current.get(wallet_id, 0) + change_cents
        self._current[wallet_id] = new_balance
        self.history.append(Message(wallet_id, change_cents))
        self.balances.append(Message(wallet_id, new_balance))
