"""Broadcast retries that resume per recipient instead of starting over.

A push-notification job sent one campaign to every subscriber in a loop. If the
push provider failed on any single send, the whole job raised, and the job
queue retried it from the first recipient. Everyone before the failure got the
message again on every attempt, and with a provider that fails now and then
the job could never get past the same point: the first users got five copies
and most users got none. This version records each delivery under the key
(campaign, recipient), skips recipients already done, retries only the
recipients that failed, and passes the same key to the provider as an
idempotency key so a send that succeeded just before a crash is not repeated.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

MAX_JOB_ATTEMPTS = 5


class ProviderError(Exception):
    """A transient failure from the push provider."""


class FlakyPushProvider:
    """Fake provider: every `fail_every`-th call fails; repeated idempotency keys are ignored."""

    def __init__(self, fail_every: int) -> None:
        self.fail_every = fail_every
        self.calls = 0
        self.received: Counter = Counter()       # recipient -> notifications on the phone
        self.seen_keys: set[str] = set()

    def send(self, recipient: str, idempotency_key: str | None = None) -> None:
        self.calls += 1
        if self.calls % self.fail_every == 0:
            raise ProviderError(f"provider timeout on call {self.calls}")
        if idempotency_key is not None and idempotency_key in self.seen_keys:
            return
        if idempotency_key is not None:
            self.seen_keys.add(idempotency_key)
        self.received[recipient] += 1


def naive_send_campaign(recipients: list[str], provider: FlakyPushProvider) -> None:
    """Original job body: one failure aborts the whole loop."""
    for recipient in recipients:
        provider.send(recipient)


def run_naive_job(recipients: list[str], provider: FlakyPushProvider) -> bool:
    """The job queue's retry policy: rerun the whole job up to MAX_JOB_ATTEMPTS times."""
    for _attempt in range(MAX_JOB_ATTEMPTS):
        try:
            naive_send_campaign(recipients, provider)
            return True
        except ProviderError:
            continue
    return False


@dataclass
class DeliveryLog:
    """Durable record of which (campaign, recipient) pairs are done (a DB table in production)."""
    delivered: set[tuple[str, str]] = field(default_factory=set)

    def is_done(self, campaign_id: str, recipient: str) -> bool:
        return (campaign_id, recipient) in self.delivered

    def mark_done(self, campaign_id: str, recipient: str) -> None:
        self.delivered.add((campaign_id, recipient))


def send_campaign_pass(campaign_id: str, recipients: list[str], provider: FlakyPushProvider,
                       log: DeliveryLog) -> list[str]:
    """One pass over the recipients not yet done; return those that failed this time."""
    failed = []
    for recipient in recipients:
        if log.is_done(campaign_id, recipient):
            continue
        try:
            provider.send(recipient, idempotency_key=f"{campaign_id}:{recipient}")
        except ProviderError:
            # One bad send must not stop the other recipients.
            failed.append(recipient)
            continue
        log.mark_done(campaign_id, recipient)
    return failed


def run_job(campaign_id: str, recipients: list[str], provider: FlakyPushProvider,
            log: DeliveryLog) -> list[str]:
    """Retry only failed recipients; return the ones still failing after all attempts."""
    remaining = list(recipients)
    for _attempt in range(MAX_JOB_ATTEMPTS):
        remaining = send_campaign_pass(campaign_id, remaining, provider, log)
        if not remaining:
            break
    return remaining


def delivery_summary(recipients: list[str], provider: FlakyPushProvider) -> dict[str, int]:
    """Recipients who got no copy, exactly one, and more than one."""
    summary = {"none": 0, "one": 0, "duplicates": 0}
    for recipient in recipients:
        copies = provider.received[recipient]
        if copies == 0:
            summary["none"] += 1
        elif copies == 1:
            summary["one"] += 1
        else:
            summary["duplicates"] += 1
    return summary
