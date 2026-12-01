import unittest

from services.shorts import clip_srt_content


class ShortsSubtitleTests(unittest.TestCase):
    def test_clip_srt_trims_and_offsets_timestamps(self):
        source = (
            "1\n00:00:08,000 --> 00:00:12,000\nFirst cue\n\n"
            "2\n00:00:14,000 --> 00:00:20,000\nSecond cue\n\n"
            "3\n00:00:30,000 --> 00:00:33,000\nOutside cue\n"
        )
        result = clip_srt_content(source, start=10, duration=5)
        self.assertIn("00:00:00,000 --> 00:00:02,000", result)
        self.assertIn("00:00:04,000 --> 00:00:05,000", result)
        self.assertNotIn("Outside cue", result)
        self.assertIn("First cue", result)
        self.assertIn("Second cue", result)


if __name__ == "__main__":
    unittest.main()
