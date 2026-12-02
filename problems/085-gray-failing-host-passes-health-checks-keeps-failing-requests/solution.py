"""Stop sending traffic to a host that passes health checks but fails real requests.

A checkout API ran behind a round-robin load balancer with four hosts. One host
had a degraded disk: its /health endpoint still answered 200, but 40% of real
requests timed out. Because the balancer only trusted the health check, that
"gray" host kept receiving a quarter of all traffic for hours.

``OutlierDetectingBalancer`` watches the outcome of real requests per host
(passive outlier detection). A host whose recent error rate is far above
normal is ejected for a while, with longer ejections each time it relapses,
and a cap ensures the balancer never ejects so many hosts that the rest melt.
"""
from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass, field

RECENT_REQUESTS_WINDOW = 20      # judge a host on its last 20 real requests
MAX_ERROR_RATE = 0.20            # healthy hosts fail well under 1%; 20% is clearly sick
BASE_EJECTION_SECONDS = 30.0     # first ejection; doubles with every relapse
MAX_EJECTION_SECONDS = 300.0     # never forget a host for more than 5 minutes
MAX_EJECTED_FRACTION = 0.5       # keep at least half the fleet in rotation


class FlakyBackend:
    """A host that fails a fixed fraction of real requests (seeded, deterministic)."""

    def __init__(self, name: str, error_rate: float, seed: int) -> None:
        self.name = name
        self.error_rate = error_rate
        self.rng = random.Random(seed)

    def health_check(self) -> bool:
        """The shallow health endpoint: answers 200 even on a degraded host."""
        return True

    def handle(self) -> bool:
        """Serve one real request; return True on success."""
        return self.rng.random() >= self.error_rate


class NaiveRoundRobinBalancer:
    """Original balancer: rotates over every host whose health check passes."""

    def __init__(self, backends: list[FlakyBackend]) -> None:
        self.backends = backends
        self.next_index = 0

    def pick(self, now: float) -> FlakyBackend:
        """Return the next healthy-looking host in rotation."""
        for _ in range(len(self.backends)):
            backend = self.backends[self.next_index % len(self.backends)]
            self.next_index += 1
            if backend.health_check():
                return backend
        raise RuntimeError("no backend passes its health check")

    def record(self, backend: FlakyBackend, succeeded: bool, now: float) -> None:
        """Request outcomes are ignored: this is exactly the bug."""


@dataclass
class HostState:
    """What the balancer remembers about one host."""

    recent_outcomes: deque = field(default_factory=lambda: deque(maxlen=RECENT_REQUESTS_WINDOW))
    ejected_until: float = 0.0
    ejection_count: int = 0

    def is_ejected(self, now: float) -> bool:
        return now < self.ejected_until

    def error_rate(self) -> float:
        failures = 0
        for succeeded in self.recent_outcomes:
            if not succeeded:
                failures += 1
        return failures / len(self.recent_outcomes)


class OutlierDetectingBalancer(NaiveRoundRobinBalancer):
    """Round robin that skips hosts whose real requests keep failing."""

    def __init__(self, backends: list[FlakyBackend]) -> None:
        super().__init__(backends)
        self.states = {backend.name: HostState() for backend in backends}

    def pick(self, now: float) -> FlakyBackend:
        """Return the next host that passes its health check and is not ejected."""
        for _ in range(len(self.backends)):
            backend = self.backends[self.next_index % len(self.backends)]
            self.next_index += 1
            if backend.health_check() and not self.states[backend.name].is_ejected(now):
                return backend
        # The ejection cap means this only happens if every health check fails.
        raise RuntimeError("no backend available")

    def record(self, backend: FlakyBackend, succeeded: bool, now: float) -> None:
        """Remember the outcome and eject the host if it is clearly an outlier."""
        state = self.states[backend.name]
        state.recent_outcomes.append(succeeded)
        if self._is_outlier(state) and self._may_eject_another(now):
            self._eject(state, now)

    def ejected_hosts(self, now: float) -> list[str]:
        """Names of hosts currently out of rotation."""
        return [name for name, state in self.states.items() if state.is_ejected(now)]

    def _is_outlier(self, state: HostState) -> bool:
        """Only judge a host once its window is full, so one early timeout cannot eject it."""
        if len(state.recent_outcomes) < RECENT_REQUESTS_WINDOW:
            return False
        return state.error_rate() > MAX_ERROR_RATE

    def _may_eject_another(self, now: float) -> bool:
        """Refuse ejections beyond the cap.

        When every host fails at once the cause is usually shared (overload, a
        bad dependency); ejecting most of the fleet would push all traffic onto
        the last hosts and turn a partial outage into a full one.
        """
        max_ejected = int(len(self.backends) * MAX_EJECTED_FRACTION)
        return len(self.ejected_hosts(now)) < max_ejected

    def _eject(self, state: HostState, now: float) -> None:
        """Take the host out, doubling the time-out on every relapse."""
        duration = BASE_EJECTION_SECONDS * (2 ** state.ejection_count)
        state.ejected_until = now + min(duration, MAX_EJECTION_SECONDS)
        state.ejection_count += 1
        # Start from a clean slate when it returns: old failures must not
        # re-eject a host that has recovered.
        state.recent_outcomes.clear()


@dataclass
class TrafficResult:
    failed: int = 0
    total: int = 0
    served_by: dict[str, int] = field(default_factory=dict)

    def failure_rate(self) -> float:
        return self.failed / self.total if self.total else 0.0


def run_traffic(balancer: NaiveRoundRobinBalancer, requests: int,
                interval_seconds: float) -> TrafficResult:
    """Send ``requests`` requests, one every ``interval_seconds`` of fake time."""
    result = TrafficResult()
    for request_number in range(requests):
        now = request_number * interval_seconds
        backend = balancer.pick(now)
        succeeded = backend.handle()
        balancer.record(backend, succeeded, now)
        result.total += 1
        if not succeeded:
            result.failed += 1
        result.served_by[backend.name] = result.served_by.get(backend.name, 0) + 1
    return result
