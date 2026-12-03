import random
import unittest

from solution import (Message, keyed_lane_schedule, lane_for, makespan_ms,
                      naive_pool_schedule, per_key_order_preserved, wrong_orders)

ORDER_COUNT = 2_000
# Handler cost per status in milliseconds: "paid" calls the fraud API.
PROCESSING_RANGE_MS = {"created": (1, 3), "paid": (2, 30), "shipped": (1, 10)}
STATUS_SEQUENCE = ("created", "paid", "shipped")
MS_BETWEEN_ORDERS = 5.0
# Gift cards are paid and delivered within milliseconds of each other.
MAX_GAP_BETWEEN_EVENTS_MS = 10.0


def order_stream(seed: int = 11) -> list[Message]:
    """2,000 orders; each order's events arrive a few ms apart, interleaved in the log."""
    rng = random.Random(seed)
    events = []
    for order_number in range(ORDER_COUNT):
        arrival = order_number * MS_BETWEEN_ORDERS
        for status in STATUS_SEQUENCE:
            low, high = PROCESSING_RANGE_MS[status]
            events.append((arrival, f"ord-{order_number}", status, rng.uniform(low, high)))
            arrival += rng.uniform(0, MAX_GAP_BETWEEN_EVENTS_MS)
    # The partition stores events in arrival order; offsets follow that order.
    events.sort(key=lambda event: event[0])
    messages = []
    for arrival, order_id, status, processing in events:
        messages.append(Message(len(messages), order_id, status, arrival, processing))
    return messages


def message(offset: int, order_id: str, status: str, processing_ms: float) -> Message:
    return Message(offset, order_id, status, arrival_ms=0.0, processing_ms=processing_ms)


class ReproduceProblem(unittest.TestCase):
    def test_most_orders_end_up_with_a_stale_status(self):
        messages = order_stream()
        wrong = wrong_orders(messages, naive_pool_schedule(messages))
        self.assertEqual(len(wrong), 1_359)

    def test_shipped_finishes_before_paid_on_the_same_order(self):
        messages = [message(0, "ord-1", "paid", 20.0), message(1, "ord-1", "shipped", 2.0)]
        completions = naive_pool_schedule(messages, workers=2)
        self.assertFalse(per_key_order_preserved(completions))
        self.assertEqual(wrong_orders(messages, completions), ["ord-1"])


class FixKeyedLanes(unittest.TestCase):
    def test_every_order_ends_with_its_latest_status(self):
        messages = order_stream()
        self.assertEqual(wrong_orders(messages, keyed_lane_schedule(messages)), [])

    def test_per_key_order_is_preserved(self):
        self.assertTrue(per_key_order_preserved(keyed_lane_schedule(order_stream())))

    def test_lanes_keep_most_of_the_pool_throughput(self):
        messages = order_stream()
        pool = makespan_ms(naive_pool_schedule(messages))
        lanes = makespan_ms(keyed_lane_schedule(messages))
        self.assertEqual((round(pool), round(lanes)), (10030, 10033))

    def test_different_orders_still_run_in_parallel(self):
        # Two orders on different lanes both finish after 10 ms, not 20.
        first, second = "ord-1", "ord-2"
        self.assertNotEqual(lane_for(first, 8), lane_for(second, 8))
        messages = [message(0, first, "paid", 10.0), message(1, second, "paid", 10.0)]
        self.assertEqual(makespan_ms(keyed_lane_schedule(messages)), 10.0)

    def test_lane_choice_is_stable_across_runs(self):
        self.assertEqual(lane_for("ord-42", 8), lane_for("ord-42", 8))
        self.assertTrue(0 <= lane_for("ord-42", 8) < 8)

    def test_single_lane_is_plain_sequential_processing(self):
        messages = order_stream()[:30]
        completions = keyed_lane_schedule(messages, lanes=1)
        finish_times = [completion.finished_ms for completion in completions]
        self.assertEqual(finish_times, sorted(finish_times))

    def test_empty_input_is_handled(self):
        self.assertEqual(keyed_lane_schedule([]), [])
        self.assertEqual(makespan_ms([]), 0.0)


if __name__ == "__main__":
    unittest.main()
