import unittest

from solution import LIVE_ALIAS, RebuildRejected, SearchCluster, naive_reindex, reindex

CATALOGUE_SIZE = 5_000


def catalogue(size: int = CATALOGUE_SIZE) -> list[str]:
    """Product titles; every tenth one is a lamp, and the lamps come last in load order."""
    titles = [f"oak chair {number}" for number in range(size - size // 10)]
    titles += [f"brass lamp {number}" for number in range(size // 10)]
    return titles


def cluster_serving_old_index_directly() -> SearchCluster:
    """How the site looked before the fix: queries hit an index named 'products'."""
    return SearchCluster(indexes={LIVE_ALIAS: catalogue()})


def cluster_serving_through_alias() -> SearchCluster:
    return SearchCluster(indexes={"products_v1": catalogue()}, aliases={LIVE_ALIAS: "products_v1"})


class SearchWatcher:
    """Runs a 'lamp' search after every loaded batch, as live traffic would."""

    def __init__(self, cluster: SearchCluster) -> None:
        self.cluster = cluster
        self.result_counts: list[int] = []

    def __call__(self) -> None:
        self.result_counts.append(len(self.cluster.search(LIVE_ALIAS, "lamp")))


class CrashAfter:
    """A batch observer that simulates the job dying after some batches."""

    def __init__(self, batches: int) -> None:
        self.remaining = batches

    def __call__(self) -> None:
        self.remaining -= 1
        if self.remaining == 0:
            raise RuntimeError("reindex worker killed")


class ReproduceProblem(unittest.TestCase):
    def test_searches_find_no_lamps_while_the_index_reloads(self):
        cluster = cluster_serving_old_index_directly()
        watcher = SearchWatcher(cluster)
        naive_reindex(cluster, catalogue(), watcher)
        self.assertEqual(watcher.result_counts, [0, 0, 0, 0, 500])

    def test_crash_halfway_leaves_a_half_filled_live_index(self):
        cluster = cluster_serving_old_index_directly()
        with self.assertRaises(RuntimeError):
            naive_reindex(cluster, catalogue(), CrashAfter(2))
        self.assertEqual(cluster.count(LIVE_ALIAS), 2_000)


class FixBuildAsideAndSwapAlias(unittest.TestCase):
    def test_searches_keep_full_results_during_the_rebuild(self):
        cluster = cluster_serving_through_alias()
        watcher = SearchWatcher(cluster)
        reindex(cluster, catalogue(), watcher)
        self.assertEqual(watcher.result_counts, [500] * 5)

    def test_alias_points_to_the_new_index_afterwards(self):
        cluster = cluster_serving_through_alias()
        new_index = reindex(cluster, catalogue(), lambda: None)
        self.assertEqual(new_index, "products_v2")
        self.assertEqual(cluster.resolve(LIVE_ALIAS), "products_v2")

    def test_old_index_is_deleted_after_the_swap(self):
        cluster = cluster_serving_through_alias()
        reindex(cluster, catalogue(), lambda: None)
        self.assertEqual(sorted(cluster.indexes), ["products_v2"])

    def test_new_products_are_searchable_after_the_swap(self):
        cluster = cluster_serving_through_alias()
        reindex(cluster, catalogue() + ["linen lamp shade"], lambda: None)
        self.assertIn("linen lamp shade", cluster.search(LIVE_ALIAS, "shade"))


class FixFailedBuildsNeverGoLive(unittest.TestCase):
    def test_crash_halfway_keeps_the_old_index_live(self):
        cluster = cluster_serving_through_alias()
        with self.assertRaises(RuntimeError):
            reindex(cluster, catalogue(), CrashAfter(2))
        self.assertEqual(cluster.resolve(LIVE_ALIAS), "products_v1")
        self.assertEqual(cluster.count(LIVE_ALIAS), CATALOGUE_SIZE)

    def test_crashed_build_is_cleaned_up(self):
        cluster = cluster_serving_through_alias()
        with self.assertRaises(RuntimeError):
            reindex(cluster, catalogue(), CrashAfter(2))
        self.assertEqual(sorted(cluster.indexes), ["products_v1"])

    def test_suspiciously_small_export_is_rejected(self):
        cluster = cluster_serving_through_alias()
        with self.assertRaisesRegex(RebuildRejected, "shrank"):
            reindex(cluster, catalogue()[:1_000], lambda: None)
        self.assertEqual(cluster.count(LIVE_ALIAS), CATALOGUE_SIZE)

    def test_first_build_on_an_empty_cluster_goes_live(self):
        cluster = SearchCluster()
        reindex(cluster, catalogue(), lambda: None)
        self.assertEqual(cluster.count(LIVE_ALIAS), CATALOGUE_SIZE)


if __name__ == "__main__":
    unittest.main()
