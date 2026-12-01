import unittest
from services.subtitles import _timestamp


class SubtitleTests(unittest.TestCase):
    def test_timestamp(self):
        self.assertEqual(_timestamp(65.432), "00:01:05,432")

    def test_timestamp_rounding(self):
        self.assertEqual(_timestamp(1.9996), "00:00:02,000")


if __name__ == "__main__":
    unittest.main()
