import unittest
from services.shorts import create_vertical_shorts


class ShortsTests(unittest.TestCase):
    def test_invalid_count_rejected_before_file_access(self):
        with self.assertRaises(ValueError):
            create_vertical_shorts("missing.mp4", "output", count=0)

    def test_invalid_duration_rejected_before_file_access(self):
        with self.assertRaises(ValueError):
            create_vertical_shorts("missing.mp4", "output", clip_seconds=10)


if __name__ == "__main__":
    unittest.main()
