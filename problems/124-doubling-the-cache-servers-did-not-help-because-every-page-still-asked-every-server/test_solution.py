import random
import unittest

from solution import CacheCluster, naive_scale_out, scale_out_with_copy

SEED = 3
OLD_SERVER_COUNT = 10
PAGE_VIEWS = 2_000
KEYS_PER_PAGE = 100
CATALOG_SIZE = 20_000


def make_page_views() -> list[tuple[str, list[str]]]:
    """Seeded page views: (visitor, the 100 keys the page needs)."""
    generator = random.Random(SEED)
    views = []
    for number in range(PAGE_VIEWS):
        products = generator.sample(range(CATALOG_SIZE), KEYS_PER_PAGE)
        views.append((f"visitor-{number}", [f"product-{product}" for product in products]))
    return views


PAGE_VIEW_LIST = make_page_views()


def run_pages(cluster: CacheCluster) -> CacheCluster:
    """Send all page views to the cluster."""
    for visitor_id, keys in PAGE_VIEW_LIST:
        cluster.load_page(visitor_id, keys)
    return cluster


def most_requests(cluster: CacheCluster) -> int:
    """Requests received by the server that got the most."""
    return max(load.requests for load in cluster.loads)


class ReproduceProblem(unittest.TestCase):
    def test_every_server_is_asked_on_almost_every_page_before_and_after(self):
        self.assertEqual(most_requests(run_pages(CacheCluster(OLD_SERVER_COUNT))), 2_000)
        self.assertEqual(most_requests(run_pages(naive_scale_out(OLD_SERVER_COUNT))), 1_995)

    def test_twice_the_servers_save_little_cpu_on_the_busiest_one(self):
        before = run_pages(CacheCluster(OLD_SERVER_COUNT)).busiest_server_cpu_us()
        after = run_pages(naive_scale_out(OLD_SERVER_COUNT)).busiest_server_cpu_us()
        self.assertEqual((before, after), (121_156, 110_465))


class FixAddsACompleteCopy(unittest.TestCase):
    def test_requests_per_server_are_about_halved(self):
        self.assertEqual(most_requests(run_pages(scale_out_with_copy(OLD_SERVER_COUNT))), 1_033)

    def test_busiest_server_does_about_half_the_work(self):
        before = run_pages(CacheCluster(OLD_SERVER_COUNT)).busiest_server_cpu_us()
        after = run_pages(scale_out_with_copy(OLD_SERVER_COUNT)).busiest_server_cpu_us()
        self.assertEqual((before, after), (121_156, 62_647))

    def test_page_only_uses_servers_of_one_group(self):
        cluster = scale_out_with_copy(OLD_SERVER_COUNT)
        for visitor_id, keys in PAGE_VIEW_LIST[:100]:
            groups = {server // cluster.servers_per_group
                      for server in cluster.servers_for_page(visitor_id, keys)}
            self.assertEqual(len(groups), 1)

    def test_page_still_asks_for_every_key_exactly_once(self):
        visitor_id, keys = PAGE_VIEW_LIST[0]
        keys_by_server = scale_out_with_copy(OLD_SERVER_COUNT).servers_for_page(visitor_id, keys)
        asked_keys = []
        for server_keys in keys_by_server.values():
            asked_keys.extend(server_keys)
        self.assertEqual(sorted(asked_keys), sorted(keys))

    def test_visitor_always_uses_the_same_servers(self):
        cluster = scale_out_with_copy(OLD_SERVER_COUNT)
        visitor_id, keys = PAGE_VIEW_LIST[0]
        self.assertEqual(cluster.servers_for_page(visitor_id, keys),
                         cluster.servers_for_page(visitor_id, keys))


class WhenPagesReadOnlyOneKey(unittest.TestCase):
    def test_adding_servers_to_one_group_works_for_single_key_reads(self):
        before = CacheCluster(OLD_SERVER_COUNT)
        after = naive_scale_out(OLD_SERVER_COUNT)
        for visitor_id, keys in PAGE_VIEW_LIST:
            before.load_page(visitor_id, keys[:1])
            after.load_page(visitor_id, keys[:1])
        self.assertLess(most_requests(after), 0.7 * most_requests(before))


class ClusterSizes(unittest.TestCase):
    def test_servers_that_do_not_divide_into_groups_are_refused(self):
        for server_count, group_count in ((5, 2), (1, 2), (4, 0)):
            with self.subTest(servers=server_count, groups=group_count):
                with self.assertRaises(ValueError):
                    CacheCluster(server_count, group_count)


if __name__ == "__main__":
    unittest.main()
