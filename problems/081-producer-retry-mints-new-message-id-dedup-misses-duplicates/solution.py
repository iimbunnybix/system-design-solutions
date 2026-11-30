"""Make consumer-side deduplication work when the producer retries.

The order service publishes "order placed" events to a broker, and the
shipping consumer drops any message id it has already processed. But the
producer generated a fresh uuid inside its *send* function, so when a publish
timed out (the broker had in fact stored it) the retry went out under a new
id, the dedup check saw two different ids, and the order shipped twice. This
module derives the message id once from the business event (order id plus
event type), before any retry, so every attempt carries the same id.
"""
from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from typing import Protocol

MAX_PUBLISH_ATTEMPTS = 3


class PublishTimeout(Exception):
    """The broker did not acknowledge in time. The message may or may not be stored."""


@dataclass(frozen=True)
class Message:
    """What goes over the wire."""

    message_id: str
    order_id: str
    event_type: str


class Broker(Protocol):
    """Anything messages can be published to."""

    def publish(self, message: Message) -> None: ...


@dataclass
class ShippingConsumer:
    """Ships an order once per distinct message id."""

    processed_ids: set[str] = field(default_factory=set)
    shipments: list[str] = field(default_factory=list)

    def handle(self, message: Message) -> None:
        """Skip ids seen before; otherwise ship and remember the id."""
        if message.message_id in self.processed_ids:
            return
        self.shipments.append(message.order_id)
        self.processed_ids.add(message.message_id)


# --- original version ----------------------------------------------------
def naive_publish(broker: Broker, order_id: str, event_type: str,
                  max_attempts: int = MAX_PUBLISH_ATTEMPTS) -> None:
    """The bug: a new random id is created on every attempt."""
    for attempt in range(max_attempts):
        message = Message(str(uuid.uuid4()), order_id, event_type)
        try:
            broker.publish(message)
            return
        except PublishTimeout:
            if attempt == max_attempts - 1:
                raise


# --- fixed version -------------------------------------------------------
def message_id_for(order_id: str, event_type: str) -> str:
    """A deterministic id for one business event.

    WHY: the id must identify the *event* ("order 42 was placed"), not the
    *send attempt*. Hashing the parts gives the same id on every retry, and
    even if the producer crashes and the event is re-published after restart.
    """
    if not order_id or not event_type:
        raise ValueError("order_id and event_type are required")
    # WHY: a separator that cannot appear in either part stops
    # ("a:b", "c") and ("a", "b:c") from producing the same text.
    key = f"{event_type}\x1f{order_id}".encode()
    return hashlib.sha256(key).hexdigest()[:32]


def publish(broker: Broker, order_id: str, event_type: str,
            max_attempts: int = MAX_PUBLISH_ATTEMPTS) -> Message:
    """Build the message once, then retry sending that exact message."""
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")
    message = Message(message_id_for(order_id, event_type), order_id, event_type)
    for attempt in range(max_attempts):
        try:
            broker.publish(message)
            return message
        except PublishTimeout:
            if attempt == max_attempts - 1:
                raise
    return message
