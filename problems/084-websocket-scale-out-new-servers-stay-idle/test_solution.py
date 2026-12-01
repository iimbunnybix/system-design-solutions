import unittest

from solution import (MAX_CONNECTION_AGE_TICKS, MAX_RECONNECTS_PER_NODE, Fleet, cpu_percent,
                      rebalance_tick, simulate_scale_out, ticks_to_balance)

OLD_NODES, NEW_NODES, PER_NODE = 4, 4, 10_000
TOTAL_NODES = OLD_NODES + NEW_NODES
TOTAL_CONNECTIONS = OLD_NODES * PER_NODE
ONE_HOUR_TICKS = 360            # 10-second ticks
FAIR_SHARE = TOTAL_CONNECTIONS // TOTAL_NODES


def run(use_rebalancer, ticks=ONE_HOUR_TICKS, seed=1):
    return simulate_scale_out(use_rebalancer, ticks, OLD_NODES, NEW_NODES, PER_NODE, seed)


def balanced_fleet(nodes=2, per_node=100):
    fleet = Fleet(nodes)
    for _ in range(nodes * per_node):
        fleet.open_connection()
    return fleet


class ReproduceProblem(unittest.TestCase):
    def test_old_servers_start_near_95_percent_cpu(self):
        self.assertAlmostEqual(cpu_percent(PER_NODE), 95.2, places=1)

    def test_new_servers_stay_nearly_idle_an_hour_after_scale_out(self):
        result = run(use_rebalancer=False)
        self.assertEqual(result.final_counts, [9100] * 4 + [900] * 4)

    def test_naive_fleet_never_balances(self):
        result = run(use_rebalancer=False)
        self.assertEqual(ticks_to_balance(result, TOTAL_NODES, TOTAL_CONNECTIONS), -1)


class FixConnectionRebalancer(unittest.TestCase):
    def test_fleet_balances_within_ten_minutes(self):
        result = run(use_rebalancer=True)
        self.assertEqual(ticks_to_balance(result, TOTAL_NODES, TOTAL_CONNECTIONS), 57)

    def test_final_loads_are_within_tolerance_of_fair_share(self):
        result = run(use_rebalancer=True)
        for count in result.final_counts:
            self.assertLessEqual(abs(count - FAIR_SHARE), FAIR_SHARE * 0.10)

    def test_no_tick_reconnects_more_than_the_cap(self):
        result = run(use_rebalancer=True, ticks=1000)   # includes max-age recycling
        self.assertLessEqual(max(result.reconnects), MAX_RECONNECTS_PER_NODE * TOTAL_NODES)

    def test_peak_reconnect_wave_is_two_percent_of_clients(self):
        result = run(use_rebalancer=True)
        self.assertEqual(max(result.reconnects), 800)

    def test_no_connections_are_lost(self):
        result = run(use_rebalancer=True, ticks=ONE_HOUR_TICKS + 5)
        fleet_total = sum(result.final_counts)
        # A few clients may still be waiting out their jitter delay.
        self.assertLessEqual(TOTAL_CONNECTIONS - fleet_total, result.reconnects[-1]
                             + result.reconnects[-2] + result.reconnects[-3])

    def test_balanced_fleet_reconnects_nobody(self):
        fleet = balanced_fleet()
        self.assertEqual(rebalance_tick(fleet), 0)

    def test_connections_past_max_age_are_recycled(self):
        fleet = balanced_fleet(per_node=50)
        for _ in range(MAX_CONNECTION_AGE_TICKS):
            fleet.advance()
        self.assertEqual(rebalance_tick(fleet), 100)

    def test_max_age_recycling_is_also_capped(self):
        fleet = balanced_fleet(per_node=500)
        for _ in range(MAX_CONNECTION_AGE_TICKS):
            fleet.advance()
        self.assertEqual(rebalance_tick(fleet, max_per_node=10), 20)

    def test_same_seed_gives_same_run(self):
        self.assertEqual(run(True, ticks=60, seed=5), run(True, ticks=60, seed=5))

    def test_scale_out_with_no_new_nodes_does_nothing(self):
        result = simulate_scale_out(True, 10, OLD_NODES, 0, PER_NODE)
        self.assertEqual(sum(result.reconnects), 0)

    def test_invalid_arguments_are_rejected(self):
        with self.assertRaises(ValueError):
            Fleet(0)
        with self.assertRaises(ValueError):
            rebalance_tick(balanced_fleet(), max_per_node=-1)
        with self.assertRaises(ValueError):
            simulate_scale_out(True, -1)


if __name__ == "__main__":
    unittest.main()
