"""Remove crashed instances from service discovery within seconds, not a day.

Instances of the pricing service registered themselves once at start-up with
a 24-hour TTL and deregistered in a shutdown hook. A clean deploy removed them
at once, but an instance that crashed (kernel panic, OOM kill, lost host)
never ran its hook, so the registry kept handing its address to clients until
the TTL ran out and about 30% of calls failed.

The fix turns registration into a short lease that every instance renews with
a heartbeat: an instance that stops heartbeating disappears after the lease
expires, however it died. Clients also eject an address after a few
consecutive connection failures, which covers the seconds before the lease
runs out.
"""
from __future__ import annotations

from dataclasses import dataclass, field

NAIVE_TTL_SECONDS = 24 * 60 * 60
LEASE_TTL_SECONDS = 30
HEARTBEAT_INTERVAL_SECONDS = 10
EJECT_AFTER_CONSECUTIVE_FAILURES = 3
EJECTION_SECONDS = 30


@dataclass
class Registry:
    """Service discovery: address -> time its registration expires."""
    ttl_seconds: int
    expires_at: dict[str, int] = field(default_factory=dict)

    def register(self, address: str, now: int) -> None:
        """Add or renew an address for ``ttl_seconds`` from now."""
        self.expires_at[address] = now + self.ttl_seconds

    def deregister(self, address: str) -> None:
        """Remove an address right away (what a clean shutdown does)."""
        self.expires_at.pop(address, None)

    def live_addresses(self, now: int) -> list[str]:
        """Addresses whose registration has not expired, in a stable order."""
        return sorted(address for address, expiry in self.expires_at.items() if expiry > now)


@dataclass
class Fleet:
    """The running instances; a crashed one keeps no shutdown hook and no heartbeat."""
    registry: Registry
    sends_heartbeats: bool
    alive: dict[str, bool] = field(default_factory=dict)

    def start(self, addresses: list[str], now: int) -> None:
        """Start instances; each registers itself once."""
        for address in addresses:
            self.alive[address] = True
            self.registry.register(address, now)

    def crash(self, address: str) -> None:
        """The process dies without running any shutdown code."""
        self.alive[address] = False

    def shut_down_cleanly(self, address: str) -> None:
        """A normal stop: the shutdown hook deregisters the instance."""
        self.alive[address] = False
        self.registry.deregister(address)

    def tick(self, now: int) -> None:
        """Every live instance renews its lease on its heartbeat interval."""
        if not self.sends_heartbeats or now % HEARTBEAT_INTERVAL_SECONDS != 0:
            return
        for address, is_alive in self.alive.items():
            if is_alive:
                self.registry.register(address, now)


@dataclass
class RoundRobinClient:
    """Original client: round robin over whatever the registry returns."""
    failures: int = 0
    next_index: int = 0

    def pick(self, addresses: list[str], now: int) -> str:
        """Choose the next address in turn."""
        address = addresses[self.next_index % len(addresses)]
        self.next_index += 1
        return address

    def record(self, address: str, succeeded: bool, now: int) -> None:
        """Count failed calls."""
        if not succeeded:
            self.failures += 1


@dataclass
class EjectingClient(RoundRobinClient):
    """Round robin that skips addresses which just failed several times in a row."""
    consecutive_failures: dict[str, int] = field(default_factory=dict)
    ejected_until: dict[str, int] = field(default_factory=dict)

    def pick(self, addresses: list[str], now: int) -> str:
        """Skip ejected addresses, unless every address is ejected."""
        usable = [a for a in addresses if self.ejected_until.get(a, 0) <= now]
        # Never eject everything: a wrong guess must not turn into a full outage.
        return super().pick(usable or addresses, now)

    def record(self, address: str, succeeded: bool, now: int) -> None:
        """Track failures in a row; eject for a while once they reach the limit."""
        super().record(address, succeeded, now)
        if succeeded:
            self.consecutive_failures[address] = 0
            return
        count = self.consecutive_failures.get(address, 0) + 1
        self.consecutive_failures[address] = count
        if count >= EJECT_AFTER_CONSECUTIVE_FAILURES:
            self.ejected_until[address] = now + EJECTION_SECONDS


def naive_setup() -> Fleet:
    """Original design: register once with a 24 h TTL, rely on the shutdown hook."""
    return Fleet(Registry(NAIVE_TTL_SECONDS), sends_heartbeats=False)


def lease_setup() -> Fleet:
    """Fix: a 30 s lease renewed by a heartbeat every 10 s."""
    return Fleet(Registry(LEASE_TTL_SECONDS), sends_heartbeats=True)


def run_traffic(fleet: Fleet, client: RoundRobinClient, start: int, seconds: int,
                requests_per_second: int) -> int:
    """Send traffic second by second; returns the client's total failed calls."""
    for now in range(start, start + seconds):
        fleet.tick(now)
        addresses = fleet.registry.live_addresses(now)
        for _ in range(requests_per_second):
            address = client.pick(addresses, now)
            client.record(address, fleet.alive.get(address, False), now)
    return client.failures
