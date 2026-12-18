import unittest

from solution import (SESSION_TTL_SECONDS, FakeClock, MemorySessionServer, RoundRobinBalancer,
                      SharedSessionStore, StatelessServer, StickyBalancer, count_logged_out)

USER_COUNT = 300
SERVER_NAMES = ["web-1", "web-2", "web-3"]


def sticky_cluster_with_users() -> tuple[StickyBalancer, dict[str, str]]:
    balancer = StickyBalancer([MemorySessionServer(name) for name in SERVER_NAMES])
    sessions = {}
    for index in range(USER_COUNT):
        user = f"user-{index}"
        sessions[balancer.login(user)] = user
    return balancer, sessions


def shared_cluster_with_users() -> tuple[RoundRobinBalancer, SharedSessionStore, FakeClock, dict[str, str]]:
    clock = FakeClock()
    store = SharedSessionStore(clock)
    balancer = RoundRobinBalancer([StatelessServer(name, store) for name in SERVER_NAMES])
    sessions = {}
    for index in range(USER_COUNT):
        user = f"user-{index}"
        sessions[balancer.pick().login(user)] = user
    return balancer, store, clock, sessions


class ReproduceProblem(unittest.TestCase):
    def test_replacing_one_server_logs_out_a_third_of_users(self):
        balancer, sessions = sticky_cluster_with_users()
        balancer.replace_server("web-1", "web-4")
        self.assertEqual(count_logged_out(sessions, balancer.current_user), 100)

    def test_rolling_deploy_of_every_server_logs_out_everyone(self):
        balancer, sessions = sticky_cluster_with_users()
        for index, name in enumerate(SERVER_NAMES):
            balancer.replace_server(name, f"web-new-{index}")
        self.assertEqual(count_logged_out(sessions, balancer.current_user), USER_COUNT)


class FixSharedSessionStore(unittest.TestCase):
    def test_rolling_deploy_logs_out_nobody(self):
        balancer, store, _clock, sessions = shared_cluster_with_users()
        for index, name in enumerate(SERVER_NAMES):
            balancer.replace_server(name, f"web-new-{index}", store)
        self.assertEqual(count_logged_out(sessions, lambda sid: balancer.pick().current_user(sid)), 0)

    def test_any_server_can_read_a_session_created_on_another(self):
        balancer, _store, _clock, sessions = shared_cluster_with_users()
        session_id, user = next(iter(sessions.items()))
        for server in balancer.servers:
            self.assertEqual(server.current_user(session_id), user)

    def test_logout_on_one_server_is_seen_by_all(self):
        balancer, _store, _clock, sessions = shared_cluster_with_users()
        session_id = next(iter(sessions))
        balancer.servers[0].logout(session_id)
        for server in balancer.servers:
            self.assertIsNone(server.current_user(session_id))

    def test_idle_session_expires_after_the_ttl(self):
        _balancer, store, clock, sessions = shared_cluster_with_users()
        session_id = next(iter(sessions))
        clock.advance(SESSION_TTL_SECONDS)
        self.assertIsNone(store.read(session_id))
        self.assertNotIn(session_id, store.sessions)

    def test_activity_keeps_the_session_alive(self):
        _balancer, store, clock, sessions = shared_cluster_with_users()
        session_id, user = next(iter(sessions.items()))
        for _ in range(5):
            clock.advance(SESSION_TTL_SECONDS - 1)
            self.assertEqual(store.read(session_id), user)

    def test_unknown_session_is_not_logged_in(self):
        _balancer, store, _clock, _sessions = shared_cluster_with_users()
        self.assertIsNone(store.read("forged-session-id"))


if __name__ == "__main__":
    unittest.main()
