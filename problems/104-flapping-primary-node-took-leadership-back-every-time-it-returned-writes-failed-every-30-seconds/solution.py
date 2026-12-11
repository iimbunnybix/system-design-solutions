"""Preemptive leader election with a flapping preferred node.

A metadata cluster always made the highest-priority live node the leader
(a "bully" rule). The preferred node, node-1, had a failing network card and
dropped off for about 10 seconds every 30. Each time it vanished, node-2 took
over; each time it came back, it immediately took leadership back. Every
change of leader stops writes for the failover time, so the cluster was
unavailable for writes about a third of the time although two healthy nodes
were always up.

The fix makes leadership sticky: a healthy leader keeps its role and a
returning node does not preempt it. Handing leadership back to the preferred
node is allowed only after that node has stayed healthy for a long hold-down
period, so a flapping node can never cause more than one failover.
"""
from __future__ import annotations

from dataclasses import dataclass, field

FAILOVER_SECONDS = 5          # writes rejected while a new leader takes over
PREFERRED_HOLD_DOWN_SECONDS = 300


@dataclass
class ElectionLog:
    leader_changes: int = 0
    write_unavailable_seconds: int = 0
    leaders: list[str] = field(default_factory=list)


def bully_leader(current: str | None, alive_by_priority: list[str],
                 healthy_for: dict[str, int]) -> str | None:
    """Original: the highest-priority live node is always the leader."""
    if not alive_by_priority:
        return None
    return alive_by_priority[0]


def sticky_leader(current: str | None, alive_by_priority: list[str],
                  healthy_for: dict[str, int]) -> str | None:
    """Fixed: keep a healthy leader; hand back to a better node only when stable."""
    if not alive_by_priority:
        return None
    if current not in alive_by_priority:
        # The leader is gone: elect the best node that is up right now.
        return alive_by_priority[0]
    for candidate in alive_by_priority:
        if candidate == current:
            break
        # A higher-priority node may take over only after a long stable run.
        if healthy_for[candidate] >= PREFERRED_HOLD_DOWN_SECONDS:
            return candidate
    return current


def flapping_schedule(up_seconds: int, down_seconds: int):
    """Node availability function: up for ``up_seconds``, then down, repeating."""
    period = up_seconds + down_seconds

    def is_up(second: int) -> bool:
        return second % period < up_seconds

    return is_up


def always_up(second: int) -> bool:
    return True


def simulate(choose_leader, schedules: dict[str, object], duration_seconds: int) -> ElectionLog:
    """Run the election once per second; ``schedules`` is in priority order."""
    log = ElectionLog()
    healthy_for = {node: 0 for node in schedules}
    leader: str | None = None
    unavailable_until = -1
    for second in range(duration_seconds):
        alive = update_health(schedules, healthy_for, second)
        new_leader = choose_leader(leader, alive, healthy_for)
        if new_leader != leader:
            if leader is not None:
                log.leader_changes += 1
            leader = new_leader
            log.leaders.append(str(leader))
            unavailable_until = second + FAILOVER_SECONDS
        if leader is None or second < unavailable_until:
            log.write_unavailable_seconds += 1
    return log


def update_health(schedules: dict[str, object], healthy_for: dict[str, int],
                  second: int) -> list[str]:
    """Advance each node's continuous-uptime counter; return live nodes in priority order."""
    alive = []
    for node, is_up in schedules.items():
        if is_up(second):
            healthy_for[node] += 1
            alive.append(node)
        else:
            healthy_for[node] = 0
    return alive
