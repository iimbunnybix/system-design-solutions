"""Login sessions kept in a shared store instead of in each web server's memory.

Each web server kept login sessions in a Python dict, and the load balancer used
sticky sessions so a user always came back to the server holding their
session. When a server was replaced (every deploy, every scale-in, every
crash) its dict was gone and its users were sent to another server that had
never heard of them: they were logged out and lost their carts. A rolling
deploy of all servers logged out every user. This version keeps sessions in a
shared store with an expiry time; servers hold no session state, so any server
can handle any request and replacing servers logs nobody out.
"""
from __future__ import annotations

import secrets
from dataclasses import dataclass, field

SESSION_TTL_SECONDS = 30 * 60


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def advance(self, seconds: float) -> None:
        self.now += seconds


def new_session_id() -> str:
    return secrets.token_urlsafe(16)


# ---------- original design: sessions in each server's memory ----------

@dataclass
class MemorySessionServer:
    name: str
    sessions: dict[str, str] = field(default_factory=dict)   # session id -> user

    def login(self, user: str) -> str:
        session_id = new_session_id()
        self.sessions[session_id] = user
        return session_id

    def current_user(self, session_id: str) -> str | None:
        return self.sessions.get(session_id)


class StickyBalancer:
    """Sends a session back to the server it was first sent to, while that server exists."""

    def __init__(self, servers: list[MemorySessionServer]) -> None:
        self.servers = list(servers)
        self.assigned: dict[str, str] = {}   # session id -> server name
        self.next_index = 0

    def pick_new_server(self) -> MemorySessionServer:
        server = self.servers[self.next_index % len(self.servers)]
        self.next_index += 1
        return server

    def server_for(self, session_id: str) -> MemorySessionServer:
        """The sticky server if it is still running; otherwise a new one."""
        by_name = {server.name: server for server in self.servers}
        name = self.assigned.get(session_id)
        if name in by_name:
            return by_name[name]
        server = self.pick_new_server()
        self.assigned[session_id] = server.name
        return server

    def login(self, user: str) -> str:
        server = self.pick_new_server()
        session_id = server.login(user)
        self.assigned[session_id] = server.name
        return session_id

    def current_user(self, session_id: str) -> str | None:
        return self.server_for(session_id).current_user(session_id)

    def replace_server(self, old_name: str, new_name: str) -> None:
        """Deploy step: an old server is stopped and a fresh, empty one starts."""
        self.servers = [server for server in self.servers if server.name != old_name]
        self.servers.append(MemorySessionServer(new_name))


# ---------- fixed design: shared session store, stateless servers ----------

@dataclass
class StoredSession:
    user: str
    expires_at: float


class SharedSessionStore:
    """Stand-in for Redis or a database table that every server talks to."""

    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.sessions: dict[str, StoredSession] = {}

    def create(self, user: str) -> str:
        session_id = new_session_id()
        self.sessions[session_id] = StoredSession(user, self.clock.now + SESSION_TTL_SECONDS)
        return session_id

    def read(self, session_id: str) -> str | None:
        """Return the user and slide the expiry forward; expired sessions are deleted."""
        stored = self.sessions.get(session_id)
        if stored is None:
            return None
        if self.clock.now >= stored.expires_at:
            del self.sessions[session_id]
            return None
        stored.expires_at = self.clock.now + SESSION_TTL_SECONDS
        return stored.user

    def delete(self, session_id: str) -> None:
        self.sessions.pop(session_id, None)


@dataclass
class StatelessServer:
    """Holds no sessions itself; every request reads the shared store."""
    name: str
    store: SharedSessionStore

    def login(self, user: str) -> str:
        return self.store.create(user)

    def current_user(self, session_id: str) -> str | None:
        return self.store.read(session_id)

    def logout(self, session_id: str) -> None:
        self.store.delete(session_id)


class RoundRobinBalancer:
    """No stickiness needed: any server can serve any session."""

    def __init__(self, servers: list[StatelessServer]) -> None:
        self.servers = list(servers)
        self.next_index = 0

    def pick(self) -> StatelessServer:
        server = self.servers[self.next_index % len(self.servers)]
        self.next_index += 1
        return server

    def replace_server(self, old_name: str, new_name: str, store: SharedSessionStore) -> None:
        self.servers = [server for server in self.servers if server.name != old_name]
        self.servers.append(StatelessServer(new_name, store))


def count_logged_out(users_by_session: dict[str, str], current_user) -> int:
    """How many sessions no longer resolve to their user."""
    logged_out = 0
    for session_id, user in users_by_session.items():
        if current_user(session_id) != user:
            logged_out += 1
    return logged_out
