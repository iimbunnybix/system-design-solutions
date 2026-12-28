import unittest

from solution import Replica, descends, naive_lww_merge, sync

ORIGINAL = "Customer reports double charge."
MUMBAI_EDIT = ORIGINAL + " Refund issued (Mumbai)."
DUBLIN_EDIT = ORIGINAL + " Escalated to billing (Dublin)."


def replicas_with_original():
    mumbai = Replica("mumbai")
    dublin = Replica("dublin")
    mumbai.write(ORIGINAL, {})
    sync(mumbai, dublin)
    return mumbai, dublin


def concurrent_edits():
    """Both agents read the same ticket and edit it before replication runs."""
    mumbai, dublin = replicas_with_original()
    _, mumbai_context = mumbai.read()
    _, dublin_context = dublin.read()
    mumbai.write(MUMBAI_EDIT, mumbai_context)
    dublin.write(DUBLIN_EDIT, dublin_context)
    return mumbai, dublin


class ReproduceProblem(unittest.TestCase):
    def test_last_write_wins_drops_the_earlier_concurrent_edit(self):
        winner = naive_lww_merge((100.0, MUMBAI_EDIT), (100.4, DUBLIN_EDIT))
        self.assertEqual(winner[1], DUBLIN_EDIT)  # the Mumbai refund note is gone


class FixConcurrentEditsAreKept(unittest.TestCase):
    def test_both_concurrent_edits_survive_replication(self):
        mumbai, dublin = concurrent_edits()
        sync(mumbai, dublin)
        for replica in (mumbai, dublin):
            values, _ = replica.read()
            self.assertCountEqual(values, [MUMBAI_EDIT, DUBLIN_EDIT])

    def test_merged_write_resolves_the_siblings_everywhere(self):
        mumbai, dublin = concurrent_edits()
        sync(mumbai, dublin)
        values, context = mumbai.read()
        merged = ORIGINAL + " Refund issued (Mumbai). Escalated to billing (Dublin)."
        mumbai.write(merged, context)
        sync(mumbai, dublin)
        self.assertEqual(dublin.read()[0], [merged])

    def test_sync_twice_changes_nothing(self):
        mumbai, dublin = concurrent_edits()
        sync(mumbai, dublin)
        sync(mumbai, dublin)
        self.assertEqual(len(mumbai.versions), 2)


class FixSequentialEditsReplace(unittest.TestCase):
    def test_edit_made_after_reading_the_other_replaces_it(self):
        mumbai, dublin = replicas_with_original()
        _, context = mumbai.read()
        mumbai.write(MUMBAI_EDIT, context)
        sync(mumbai, dublin)
        _, context = dublin.read()
        dublin.write(MUMBAI_EDIT + " Closed.", context)
        sync(mumbai, dublin)
        self.assertEqual(mumbai.read()[0], [MUMBAI_EDIT + " Closed."])

    def test_stale_replica_does_not_bring_back_an_old_value(self):
        mumbai, dublin = replicas_with_original()
        mumbai.write(MUMBAI_EDIT, mumbai.read()[1])
        sync(mumbai, dublin)
        sync(dublin, mumbai)
        self.assertEqual(dublin.read()[0], [MUMBAI_EDIT])


class FixVersionVectorRules(unittest.TestCase):
    def test_vector_descends_from_itself(self):
        self.assertTrue(descends({"a": 1}, {"a": 1}))

    def test_concurrent_vectors_descend_from_neither(self):
        self.assertFalse(descends({"a": 2, "b": 1}, {"a": 1, "b": 2}))
        self.assertFalse(descends({"a": 1, "b": 2}, {"a": 2, "b": 1}))

    def test_missing_replica_counts_as_zero(self):
        self.assertTrue(descends({"a": 1, "b": 1}, {"a": 1}))


if __name__ == "__main__":
    unittest.main()
