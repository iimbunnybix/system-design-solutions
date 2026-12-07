import unittest

from solution import (Cluster, Entry, Server, figure_8_until_old_entry_on_majority,
                      figure_8_with_leader_change, log_is_at_least_as_up_to_date,
                      majority, naive_commit_index, raft_commit_index)

OLD_ENTRY = (1, Entry(term=2, command="x=2"))
OWN_ENTRY = (2, Entry(term=4, command="x=4"))


def commands_on(cluster: Cluster, name: str) -> list[str]:
    return [entry.command for entry in cluster.servers[name].log]


class ReproduceProblem(unittest.TestCase):
    def test_old_term_entry_on_majority_is_acknowledged(self):
        cluster = figure_8_until_old_entry_on_majority(naive_commit_index)
        self.assertEqual(cluster.acknowledged, [OLD_ENTRY])
        for name in ["S1", "S2", "S3"]:
            self.assertEqual(commands_on(cluster, name)[0], "x=2")

    def test_server_with_newer_last_term_still_wins_the_next_election(self):
        _, s5_won = figure_8_with_leader_change(naive_commit_index)
        self.assertTrue(s5_won)

    def test_acknowledged_write_is_overwritten_on_every_server(self):
        cluster, _ = figure_8_with_leader_change(naive_commit_index)
        self.assertEqual(cluster.lost_acknowledged_writes(), [OLD_ENTRY])
        for name in ["S1", "S2", "S3", "S4", "S5"]:
            self.assertEqual(commands_on(cluster, name), ["x=3"])


class FixOnlyCountCurrentTermEntries(unittest.TestCase):
    def test_old_term_entry_is_not_committed_by_counting_replicas(self):
        cluster = figure_8_until_old_entry_on_majority(raft_commit_index)
        self.assertEqual(cluster.commit_index, 0)
        self.assertEqual(cluster.acknowledged, [])

    def test_overwrite_after_leader_change_loses_no_acknowledged_write(self):
        cluster, s5_won = figure_8_with_leader_change(raft_commit_index)
        self.assertTrue(s5_won)   # overwriting an uncommitted entry is allowed
        self.assertEqual(cluster.lost_acknowledged_writes(), [])

    def test_committing_own_term_entry_commits_older_entry_indirectly(self):
        cluster, _ = figure_8_with_leader_change(raft_commit_index, own_entry_replicated=True)
        self.assertEqual(cluster.acknowledged, [OLD_ENTRY, OWN_ENTRY])

    def test_server_missing_committed_entries_can_no_longer_win(self):
        _, s5_won = figure_8_with_leader_change(raft_commit_index, own_entry_replicated=True)
        self.assertFalse(s5_won)

    def test_both_rules_agree_when_every_entry_is_from_current_term(self):
        leader = Server("S1", [Entry(3, "a"), Entry(3, "b")], current_term=3)
        match_index = {"S1": 2, "S2": 2, "S3": 1, "S4": 0, "S5": 0}
        self.assertEqual(naive_commit_index(leader, match_index, 0), 1)
        self.assertEqual(raft_commit_index(leader, match_index, 0), 1)


class BuildingBlocks(unittest.TestCase):
    def test_majority_of_five_is_three(self):
        self.assertEqual(majority(5), 3)

    def test_later_last_term_beats_a_longer_log(self):
        longer_old = Server("A", [Entry(2, "a"), Entry(2, "b"), Entry(2, "c")])
        shorter_newer = Server("B", [Entry(3, "x")])
        self.assertTrue(log_is_at_least_as_up_to_date(shorter_newer, longer_old))
        self.assertFalse(log_is_at_least_as_up_to_date(longer_old, shorter_newer))

    def test_same_last_term_longer_log_wins(self):
        short = Server("A", [Entry(2, "a")])
        long = Server("B", [Entry(2, "a"), Entry(2, "b")])
        self.assertFalse(log_is_at_least_as_up_to_date(short, long))

    def test_election_without_majority_fails(self):
        cluster = Cluster(raft_commit_index)
        self.assertFalse(cluster.elect("S1", ["S2"], term=1))
        self.assertIsNone(cluster.leader)

    def test_voter_refuses_a_term_it_has_already_seen(self):
        cluster = Cluster(raft_commit_index)
        self.assertTrue(cluster.elect("S1", ["S2", "S3"], term=2))
        self.assertFalse(cluster.elect("S4", ["S2", "S3"], term=2))

    def test_replicate_drops_conflicting_entries_and_everything_after(self):
        cluster = Cluster(raft_commit_index)
        cluster.servers["S2"].log = [Entry(1, "stale"), Entry(1, "stale-2")]
        cluster.elect("S1", ["S3", "S4"], term=2)
        cluster.client_write("fresh")
        cluster.replicate("S2", up_to_index=1)
        self.assertEqual(commands_on(cluster, "S2"), ["fresh"])

    def test_write_without_leader_is_rejected(self):
        with self.assertRaises(RuntimeError):
            Cluster(raft_commit_index).client_write("x=1")


if __name__ == "__main__":
    unittest.main()
