"""Keep heartbeats from waiting behind bulk data on a shared connection.

Storage nodes sent heartbeats to the cluster manager over the same TCP
connection that carried re-replication data. A 64 MB chunk takes 6.4 s on a
10 MB/s link, so a heartbeat sent just after a burst of chunks waited in line
behind all of them. The manager saw no heartbeat for longer than its 5 s
timeout and declared a perfectly healthy node dead, which started even more
re-replication.

The fix sends bulk data in small frames and lets control messages (such as
heartbeats) jump ahead of queued bulk frames, the way HTTP/2 multiplexes
streams. A heartbeat now waits at most one frame (0.1 s here).
"""
from __future__ import annotations

from dataclasses import dataclass

MEGABYTE = 1_000_000
LINK_BYTES_PER_SECOND = 10 * MEGABYTE
HEARTBEAT_BYTES = 100
CHUNK_BYTES = 64 * MEGABYTE
FRAME_BYTES = 1 * MEGABYTE
FAILURE_TIMEOUT_SECONDS = 5.0
CONTROL = "control"
BULK = "bulk"


@dataclass(frozen=True)
class Message:
    sent_at: float
    size_bytes: int
    kind: str  # CONTROL or BULK
    name: str


def transmit_seconds(size_bytes: int) -> float:
    return size_bytes / LINK_BYTES_PER_SECOND


def naive_fifo_link(messages: list[Message]) -> dict[str, float]:
    """Original connection: one queue, each message sent whole, in send order."""
    arrivals = {}
    link_free_at = 0.0
    for message in sorted(messages, key=lambda item: item.sent_at):
        start = max(message.sent_at, link_free_at)
        link_free_at = start + transmit_seconds(message.size_bytes)
        arrivals[message.name] = link_free_at
    return arrivals


def split_into_frames(message: Message) -> list[tuple[Message, int]]:
    """Bulk messages become FRAME_BYTES pieces; control messages stay whole."""
    if message.kind == CONTROL:
        return [(message, message.size_bytes)]
    frames = []
    remaining = message.size_bytes
    while remaining > 0:
        frame_size = min(FRAME_BYTES, remaining)
        frames.append((message, frame_size))
        remaining -= frame_size
    return frames


def next_frame_index(pending: list[tuple[Message, int]], now: float) -> int | None:
    """Pick the first ready control frame, else the first ready bulk frame."""
    first_ready_bulk = None
    for index, (message, _) in enumerate(pending):
        if message.sent_at > now:
            continue
        if message.kind == CONTROL:
            return index
        if first_ready_bulk is None:
            first_ready_bulk = index
    return first_ready_bulk


def framed_priority_link(messages: list[Message]) -> dict[str, float]:
    """Fixed connection: bulk data in frames, control frames always go next."""
    pending = []
    for message in sorted(messages, key=lambda item: item.sent_at):
        pending.extend(split_into_frames(message))
    arrivals: dict[str, float] = {}
    now = 0.0
    while pending:
        index = next_frame_index(pending, now)
        if index is None:
            # Nothing is ready yet: the link idles until the next message is sent.
            now = min(message.sent_at for message, _ in pending)
            continue
        message, frame_size = pending.pop(index)
        now += transmit_seconds(frame_size)
        # A message has arrived when its last frame has.
        arrivals[message.name] = now
    return arrivals


def longest_heartbeat_gap(arrival_times: list[float]) -> float:
    """Longest time the manager went without hearing a heartbeat."""
    ordered = sorted(arrival_times)
    longest = 0.0
    for earlier, later in zip(ordered, ordered[1:]):
        longest = max(longest, later - earlier)
    return longest


def declared_dead(arrival_times: list[float]) -> bool:
    return longest_heartbeat_gap(arrival_times) > FAILURE_TIMEOUT_SECONDS
