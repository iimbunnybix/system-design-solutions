import unittest

from solution import (BULK, CHUNK_BYTES, CONTROL, FRAME_BYTES, HEARTBEAT_BYTES, Message,
                      declared_dead, framed_priority_link, longest_heartbeat_gap, naive_fifo_link,
                      split_into_frames, transmit_seconds)

HEARTBEAT_SECONDS = 25
CHUNKS_IN_BURST = 3


def heartbeats() -> list[Message]:
    """One heartbeat a second."""
    return [Message(float(second), HEARTBEAT_BYTES, CONTROL, f"hb-{second}")
            for second in range(HEARTBEAT_SECONDS)]


def replication_burst() -> list[Message]:
    """Three 64 MB chunks queued at once, half a second in."""
    return [Message(0.5, CHUNK_BYTES, BULK, f"chunk-{index}") for index in range(CHUNKS_IN_BURST)]


def heartbeat_arrivals(link) -> list[float]:
    arrivals = link(heartbeats() + replication_burst())
    return [time for name, time in arrivals.items() if name.startswith("hb-")]


class ReproduceProblem(unittest.TestCase):
    def test_healthy_node_is_declared_dead_during_the_burst(self):
        self.assertTrue(declared_dead(heartbeat_arrivals(naive_fifo_link)))

    def test_heartbeat_waits_behind_all_three_chunks(self):
        arrivals = naive_fifo_link(heartbeats() + replication_burst())
        self.assertAlmostEqual(arrivals["hb-1"], 0.5 + 3 * 6.4, places=3)

    def test_heartbeats_without_bulk_traffic_are_fine(self):
        arrivals = naive_fifo_link(heartbeats())
        self.assertFalse(declared_dead(list(arrivals.values())))


class FixFramedPriorityLink(unittest.TestCase):
    def test_node_stays_alive_during_the_burst(self):
        self.assertFalse(declared_dead(heartbeat_arrivals(framed_priority_link)))

    def test_heartbeat_delay_is_at_most_one_frame(self):
        arrivals = framed_priority_link(heartbeats() + replication_burst())
        # Worst case: a frame has just started, then the heartbeat itself is sent.
        worst_delay = transmit_seconds(FRAME_BYTES + HEARTBEAT_BYTES)
        for second in range(HEARTBEAT_SECONDS):
            self.assertLessEqual(arrivals[f"hb-{second}"] - second, worst_delay + 1e-9)

    def test_bulk_data_still_arrives_complete_and_almost_as_fast(self):
        arrivals = framed_priority_link(heartbeats() + replication_burst())
        # 192 MB at 10 MB/s is 19.2 s; the heartbeats add only microseconds.
        self.assertAlmostEqual(arrivals["chunk-2"], 0.5 + 19.2, places=2)

    def test_chunk_is_split_into_one_megabyte_frames(self):
        frames = split_into_frames(Message(0.0, CHUNK_BYTES, BULK, "c"))
        self.assertEqual(len(frames), 64)

    def test_heartbeat_is_never_split(self):
        self.assertEqual(len(split_into_frames(Message(0.0, HEARTBEAT_BYTES, CONTROL, "h"))), 1)

    def test_idle_link_waits_for_the_next_message(self):
        arrivals = framed_priority_link([Message(3.0, HEARTBEAT_BYTES, CONTROL, "late")])
        self.assertAlmostEqual(arrivals["late"], 3.0, places=4)


class DetectorBasics(unittest.TestCase):
    def test_gap_is_measured_between_consecutive_heartbeats(self):
        self.assertEqual(longest_heartbeat_gap([0.0, 1.0, 7.0, 8.0]), 6.0)

    def test_single_heartbeat_has_no_gap(self):
        self.assertEqual(longest_heartbeat_gap([2.0]), 0.0)


if __name__ == "__main__":
    unittest.main()
