import unittest

from solution import (
    GRACE_PERIOD_SECONDS,
    BlobMissing,
    BlobStore,
    PhotoDatabase,
    collect_garbage,
    finish_upload,
    naive_collect_garbage,
    naive_finish_upload,
)

UPLOAD_STARTED = 1_000.0
CLEANER_RUNS_AFTER = 30.0   # the cleaner happens to run mid-upload


def store_with_old_photo() -> tuple[BlobStore, PhotoDatabase]:
    """One committed photo from yesterday, plus nothing else."""
    store = BlobStore()
    database = PhotoDatabase()
    store.put("old.jpg", UPLOAD_STARTED - 86_400)
    database.rows["photo-old"] = "old.jpg"
    return store, database


class ReproduceProblem(unittest.TestCase):
    def test_cleaner_deletes_an_upload_in_flight(self):
        store, database = store_with_old_photo()
        store.put("new.jpg", UPLOAD_STARTED)
        deleted = naive_collect_garbage(store, database)
        self.assertEqual(deleted, ["new.jpg"])

    def test_row_committed_afterwards_points_at_nothing(self):
        store, database = store_with_old_photo()
        store.put("new.jpg", UPLOAD_STARTED)
        naive_collect_garbage(store, database)
        naive_finish_upload(database, "photo-new", "new.jpg")
        self.assertFalse(store.exists(database.rows["photo-new"]))


class FixGracePeriod(unittest.TestCase):
    def test_upload_in_flight_survives_the_cleaner(self):
        store, database = store_with_old_photo()
        store.put("new.jpg", UPLOAD_STARTED)
        collect_garbage(store, database, UPLOAD_STARTED + CLEANER_RUNS_AFTER)
        finish_upload(store, database, "photo-new", "new.jpg")
        self.assertTrue(store.exists(database.rows["photo-new"]))

    def test_abandoned_upload_is_deleted_after_the_grace_period(self):
        store, database = store_with_old_photo()
        store.put("abandoned.jpg", UPLOAD_STARTED)
        deleted = collect_garbage(store, database, UPLOAD_STARTED + GRACE_PERIOD_SECONDS)
        self.assertEqual(deleted, ["abandoned.jpg"])

    def test_abandoned_upload_is_kept_one_second_before_the_grace_period(self):
        store, database = store_with_old_photo()
        store.put("abandoned.jpg", UPLOAD_STARTED)
        deleted = collect_garbage(store, database, UPLOAD_STARTED + GRACE_PERIOD_SECONDS - 1)
        self.assertEqual(deleted, [])

    def test_old_referenced_blob_is_never_deleted(self):
        store, database = store_with_old_photo()
        collect_garbage(store, database, UPLOAD_STARTED + 10 * GRACE_PERIOD_SECONDS)
        self.assertTrue(store.exists("old.jpg"))


class FixCommitChecksBlob(unittest.TestCase):
    def test_commit_after_the_blob_was_removed_fails_instead_of_saving_a_broken_row(self):
        store, database = store_with_old_photo()
        store.put("slow.jpg", UPLOAD_STARTED)
        collect_garbage(store, database, UPLOAD_STARTED + GRACE_PERIOD_SECONDS)
        with self.assertRaises(BlobMissing):
            finish_upload(store, database, "photo-slow", "slow.jpg")
        self.assertNotIn("photo-slow", database.rows)

    def test_normal_upload_commits(self):
        store, database = store_with_old_photo()
        store.put("new.jpg", UPLOAD_STARTED)
        finish_upload(store, database, "photo-new", "new.jpg")
        self.assertEqual(database.rows["photo-new"], "new.jpg")


if __name__ == "__main__":
    unittest.main()
