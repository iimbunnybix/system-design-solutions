import threading
import unittest

from solution import (NaiveNode, PaymentProvider, PaymentRequest, RoundRobinLoadBalancer,
                      SharedIdempotencyStore, SharedStoreNode)

NODE_COUNT = 4
RETRIES = 3


def checkout_request(key: str = "order-1001-attempt") -> PaymentRequest:
    return PaymentRequest(key, "card-ending-4242", 4_999)


def naive_cluster(node_count: int = NODE_COUNT):
    provider = PaymentProvider()
    nodes = [NaiveNode(provider) for _ in range(node_count)]
    return provider, RoundRobinLoadBalancer(nodes)


def fixed_cluster(node_count: int = NODE_COUNT):
    provider = PaymentProvider()
    store = SharedIdempotencyStore()
    nodes = [SharedStoreNode(provider, store) for _ in range(node_count)]
    return provider, store, nodes, RoundRobinLoadBalancer(nodes)


class FlakyProvider(PaymentProvider):
    """Fails the first call (e.g. a network error before charging)."""

    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    def charge(self, card: str, amount_cents: int) -> str:
        self.calls += 1
        if self.calls == 1:
            raise ConnectionError("provider unreachable")
        return super().charge(card, amount_cents)


class ReproduceProblem(unittest.TestCase):
    def test_single_node_deduplicates_retries(self):
        provider, balancer = naive_cluster(node_count=1)
        for _ in range(1 + RETRIES):
            balancer.send(checkout_request())
        self.assertEqual(len(provider.charges), 1)

    def test_retries_across_nodes_charge_the_card_again(self):
        provider, balancer = naive_cluster()
        for _ in range(1 + RETRIES):
            balancer.send(checkout_request())
        self.assertEqual(len(provider.charges), 4)


class FixSharedIdempotencyStore(unittest.TestCase):
    def test_retries_across_nodes_charge_once(self):
        provider, store, nodes, balancer = fixed_cluster()
        responses = [balancer.send(checkout_request()) for _ in range(1 + RETRIES)]
        self.assertEqual(len(provider.charges), 1)
        self.assertEqual({response.charge_id for response in responses}, {"charge-1"})

    def test_different_keys_are_separate_payments(self):
        provider, store, nodes, balancer = fixed_cluster()
        balancer.send(checkout_request("key-a"))
        balancer.send(checkout_request("key-b"))
        self.assertEqual(len(provider.charges), 2)

    def test_duplicate_while_first_is_running_gets_409(self):
        provider, store, nodes, balancer = fixed_cluster()
        store.reserve("key-busy")
        response = nodes[1].handle(checkout_request("key-busy"))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(provider.charges, [])

    def test_failed_charge_releases_the_key_for_a_retry(self):
        provider = FlakyProvider()
        store = SharedIdempotencyStore()
        nodes = [SharedStoreNode(provider, store) for _ in range(2)]
        with self.assertRaises(ConnectionError):
            nodes[0].handle(checkout_request())
        response = nodes[1].handle(checkout_request())
        self.assertEqual(response.status_code, 201)
        self.assertEqual(len(provider.charges), 1)

    def test_simultaneous_duplicates_on_many_threads_charge_once(self):
        provider, store, nodes, balancer = fixed_cluster()
        barrier = threading.Barrier(8)

        def send_from_node(node: SharedStoreNode) -> None:
            barrier.wait()
            node.handle(checkout_request("key-race"))

        threads = [threading.Thread(target=send_from_node, args=(nodes[index % NODE_COUNT],))
                   for index in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(provider.charges), 1)


if __name__ == "__main__":
    unittest.main()
