"""Split a nightly job so that one slow machine cannot delay everybody.

A job gave each of its 20 machines an equal share of the work before it
started. One machine had a failing disk and worked at a quarter of the normal
speed. The other 19 finished early and waited for it. This version cuts the
work into many small pieces. A machine takes the next piece when it is done
with the last one, so a slow machine simply does fewer of them.
"""
from __future__ import annotations

import heapq
import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Machine:
    name: str
    items_per_minute: float


@dataclass(frozen=True)
class JobResult:
    finished_after_minutes: float
    items_done: dict[str, int]


def check_input(item_count: int, machines: list[Machine]) -> None:
    """Refuse jobs that can never finish."""
    if item_count < 0:
        raise ValueError("the number of items cannot be negative")
    if not machines:
        raise ValueError("at least one machine is needed")
    for machine in machines:
        if machine.items_per_minute <= 0:
            raise ValueError(f"{machine.name} does not work at all")


def naive_run_job(item_count: int, machines: list[Machine]) -> JobResult:
    """Original plan: equal shares, fixed before the start. The slowest machine sets the end."""
    check_input(item_count, machines)
    share, left_over = divmod(item_count, len(machines))
    items_done = {}
    finished_after = 0.0
    for index, machine in enumerate(machines):
        # The first machines take one extra item each if the division is not exact.
        items = share + 1 if index < left_over else share
        items_done[machine.name] = items
        finished_after = max(finished_after, items / machine.items_per_minute)
    return JobResult(finished_after, items_done)


def split_into_pieces(item_count: int, piece_size: int) -> list[int]:
    """Sizes of the pieces; the last one may be smaller."""
    if piece_size < 1:
        raise ValueError("a piece needs at least one item")
    pieces = []
    for start in range(0, item_count, piece_size):
        pieces.append(min(piece_size, item_count - start))
    return pieces


def run_job(item_count: int, machines: list[Machine], piece_size: int,
            minutes_per_fetch: float = 0.0) -> JobResult:
    """Fixed plan: whoever is free takes the next piece from one shared list.

    This simulates the machines. `minutes_per_fetch` is the time a machine
    needs to ask for a piece, which is why pieces must not be too small.
    """
    check_input(item_count, machines)
    items_done = {machine.name: 0 for machine in machines}
    finished_after = 0.0
    # The heap always gives us the machine that is free first. The index
    # settles ties, because machines themselves cannot be compared.
    free_at = [(0.0, index) for index in range(len(machines))]
    for piece in split_into_pieces(item_count, piece_size):
        start_time, index = heapq.heappop(free_at)
        machine = machines[index]
        end_time = start_time + minutes_per_fetch + piece / machine.items_per_minute
        items_done[machine.name] += piece
        finished_after = max(finished_after, end_time)
        heapq.heappush(free_at, (end_time, index))
    return JobResult(finished_after, items_done)


def best_possible_minutes(item_count: int, machines: list[Machine]) -> float:
    """Lower limit: all machines work at full speed until the very end."""
    check_input(item_count, machines)
    return item_count / math.fsum(machine.items_per_minute for machine in machines)
