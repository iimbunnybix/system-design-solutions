import unittest

from solution import (FIXED_CHUNK_SIZE, MAX_CHUNK_SIZE, MIN_CHUNK_SIZE, ChunkStore,
                      bytes_resent_after_edit, content_defined_chunks, insert_bytes,
                      naive_fixed_size_chunks, random_file)

ONE_MIB = 1 << 20
ORIGINAL = random_file(ONE_MIB, seed=42)
ONE_BYTE_NEAR_START = insert_bytes(ORIGINAL, 100, b"!")
FIVE_BYTES_IN_MIDDLE = insert_bytes(ORIGINAL, 500_000, b"hello")


class ReproduceProblem(unittest.TestCase):
    def test_one_byte_insert_near_start_resends_the_whole_file(self):
        sent = bytes_resent_after_edit(ORIGINAL, ONE_BYTE_NEAR_START, naive_fixed_size_chunks)
        self.assertEqual(sent, ONE_MIB + 1)

    def test_insert_in_the_middle_resends_everything_after_it(self):
        sent = bytes_resent_after_edit(ORIGINAL, FIVE_BYTES_IN_MIDDLE, naive_fixed_size_chunks)
        self.assertGreater(sent, ONE_MIB - 500_000)

    def test_in_place_edit_is_cheap_with_fixed_chunks(self):
        flipped = ORIGINAL[:500_000] + bytes([ORIGINAL[500_000] ^ 1]) + ORIGINAL[500_001:]
        self.assertEqual(bytes_resent_after_edit(ORIGINAL, flipped, naive_fixed_size_chunks),
                         FIXED_CHUNK_SIZE)


class FixContentDefinedChunking(unittest.TestCase):
    def test_one_byte_insert_near_start_resends_only_one_chunk(self):
        sent = bytes_resent_after_edit(ORIGINAL, ONE_BYTE_NEAR_START, content_defined_chunks)
        self.assertLessEqual(sent, MAX_CHUNK_SIZE)

    def test_insert_in_the_middle_resends_at_most_two_max_chunks(self):
        sent = bytes_resent_after_edit(ORIGINAL, FIVE_BYTES_IN_MIDDLE, content_defined_chunks)
        self.assertLessEqual(sent, 2 * MAX_CHUNK_SIZE)

    def test_chunks_respect_min_and_max_size(self):
        chunks = content_defined_chunks(ORIGINAL)
        for chunk in chunks[:-1]:
            self.assertGreaterEqual(len(chunk), MIN_CHUNK_SIZE)
            self.assertLessEqual(len(chunk), MAX_CHUNK_SIZE)

    def test_chunks_reassemble_to_the_original_bytes(self):
        self.assertEqual(b"".join(content_defined_chunks(ORIGINAL)), ORIGINAL)

    def test_chunking_is_deterministic_across_calls(self):
        self.assertEqual(content_defined_chunks(ORIGINAL[:200_000]),
                         content_defined_chunks(ORIGINAL[:200_000]))


class EdgeCases(unittest.TestCase):
    def test_empty_file_has_no_chunks(self):
        self.assertEqual(content_defined_chunks(b""), [])
        self.assertEqual(naive_fixed_size_chunks(b""), [])

    def test_file_smaller_than_min_chunk_is_one_chunk(self):
        small = random_file(MIN_CHUNK_SIZE - 1, seed=1)
        self.assertEqual(content_defined_chunks(small), [small])

    def test_repetitive_content_is_cut_at_max_chunk_size(self):
        zeros = bytes(3 * MAX_CHUNK_SIZE)
        sizes = [len(chunk) for chunk in content_defined_chunks(zeros)]
        self.assertEqual(sizes, [MAX_CHUNK_SIZE] * 3)

    def test_unchanged_file_uploads_nothing_the_second_time(self):
        self.assertEqual(bytes_resent_after_edit(ORIGINAL, ORIGINAL, content_defined_chunks), 0)

    def test_store_rebuilds_the_edited_file_from_its_manifest(self):
        store = ChunkStore()
        store.upload_file(ORIGINAL, content_defined_chunks)
        store.upload_file(FIVE_BYTES_IN_MIDDLE, content_defined_chunks)
        manifest = store.manifest(FIVE_BYTES_IN_MIDDLE, content_defined_chunks)
        self.assertEqual(store.rebuild(manifest), FIVE_BYTES_IN_MIDDLE)


if __name__ == "__main__":
    unittest.main()
