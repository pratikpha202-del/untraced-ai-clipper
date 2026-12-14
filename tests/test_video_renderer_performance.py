import os
import unittest
from unittest.mock import patch

from services.video_renderer import ffmpeg_encoding_options


class FfmpegEncodingOptionsTests(unittest.TestCase):
    def test_default_uses_faster_preset_and_auto_threads(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(
                ffmpeg_encoding_options(),
                ["-preset", "superfast", "-crf", "23", "-threads", "0"],
            )

    def test_allows_explicit_quality_speed_tradeoff(self):
        with patch.dict(os.environ, {"UNTRACED_FFMPEG_PRESET": "fast"}):
            self.assertEqual(
                ffmpeg_encoding_options(),
                ["-preset", "fast", "-crf", "23", "-threads", "0"],
            )

    def test_rejects_unsafe_or_unknown_preset_values(self):
        with patch.dict(os.environ, {"UNTRACED_FFMPEG_PRESET": "not-a-preset; rm -rf /"}):
            self.assertEqual(ffmpeg_encoding_options()[1], "superfast")


if __name__ == "__main__":
    unittest.main()
