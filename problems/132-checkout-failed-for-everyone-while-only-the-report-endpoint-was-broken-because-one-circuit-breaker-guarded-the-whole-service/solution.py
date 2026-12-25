"""Give each downstream endpoint its own circuit breaker, so one broken endpoint cannot block the rest.

The checkout service called the billing service through one circuit breaker for
the whole billing service. At month end, billing's slow report endpoint started
failing every call; report calls were the majority of traffic, so the shared
breaker opened, and it then also rejected checkout's calls to billing's
perfectly healthy charge endpoint. Customers could not pay. The fix keys
breakers by (service, endpoint), so failures only stop calls that would fail.
"""
from __future__ import annotations

from collections import deque

WINDOW_CALLS = 20             # outcomes remembered per breaker
MIN_CALLS = 10                # do not judge on fewer calls than this
FAILURE_RATIO_TO_OPEN = 0.5   # open when half the recent calls failed
OPEN_SECONDS = 30             # how long to reject before trying again


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def time(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class CircuitBreaker:
    """Closed -> open after too many failures -> one trial call after OPEN_SECONDS."""

    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.outcomes: deque[bool] = deque(maxlen=WINDOW_CALLS)   # True = success
        self.opened_at: float | None = None
        self.trial_in_flight = False

    def allow(self) -> bool:
        if self.opened_at is None:
            return True
        if self.clock.time() - self.opened_at < OPEN_SECONDS or self.trial_in_flight:
            return False
        # Half-open: let exactly one call through to test the dependency.
        self.trial_in_flight = True
        return True

    def record(self, success: bool) -> None:
        if self.trial_in_flight:
            self.trial_in_flight = False
            self.opened_at = None if success else self.clock.time()
            self.outcomes.clear()
            return
        self.outcomes.append(success)
        if len(self.outcomes) >= MIN_CALLS and self._failure_ratio() >= FAILURE_RATIO_TO_OPEN:
            self.opened_at = self.clock.time()

    def _failure_ratio(self) -> float:
        failures = 0
        for success in self.outcomes:
            if not success:
                failures += 1
        return failures / len(self.outcomes)


class BillingService:
    """The dependency: the report endpoint is broken, the charge endpoint is fine."""

    def __init__(self, broken_endpoints: set[str]) -> None:
        self.broken_endpoints = broken_endpoints

    def call(self, endpoint: str) -> bool:
        return endpoint not in self.broken_endpoints


class NaiveClient:
    """Original client: one breaker for everything sent to the billing service."""

    def __init__(self, billing: BillingService, clock: FakeClock) -> None:
        self.billing = billing
        self.breaker = CircuitBreaker(clock)

    def call(self, endpoint: str) -> bool:
        # The bug: the breaker cannot tell a broken report from a healthy charge.
        if not self.breaker.allow():
            return False
        success = self.billing.call(endpoint)
        self.breaker.record(success)
        return success


class PerEndpointClient:
    """Fixed client: a separate breaker per endpoint, created on first use."""

    def __init__(self, billing: BillingService, clock: FakeClock) -> None:
        self.billing = billing
        self.clock = clock
        self.breakers: dict[str, CircuitBreaker] = {}

    def breaker_for(self, endpoint: str) -> CircuitBreaker:
        if endpoint not in self.breakers:
            self.breakers[endpoint] = CircuitBreaker(self.clock)
        return self.breakers[endpoint]

    def call(self, endpoint: str) -> bool:
        breaker = self.breaker_for(endpoint)
        if not breaker.allow():
            return False
        success = self.billing.call(endpoint)
        breaker.record(success)
        return success


def charge_success_rate(client: NaiveClient | PerEndpointClient, clock: FakeClock,
                        calls_each_second: list[str], seconds: int) -> float:
    """Replay a traffic mix for some seconds; return the share of charge calls that succeeded."""
    charges = 0
    charge_successes = 0
    for _ in range(seconds):
        for endpoint in calls_each_second:
            success = client.call(endpoint)
            if endpoint == "charge":
                charges += 1
                charge_successes += 1 if success else 0
        clock.advance(1)
    return charge_successes / charges
