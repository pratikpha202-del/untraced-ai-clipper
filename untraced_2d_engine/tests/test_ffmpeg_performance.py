import os
import unittest
from unittest.mock import patch

from untraced_2d_engine.engine import _ffmpeg_encoding_options


class FfmpegEncodingOptionsTests(unittest.TestCase):
    def test_defaults_to_speed_oriented_animation_profile(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(
                _ffmpeg_encoding_options(),
                ["-preset", "veryfast", "-crf", "23", "-tune", "animation", "-threads", "0"],
            )

    def test_allows_supported_preset_and_bounded_crf_override(self):
        with patch.dict(os.environ, {
            "UNTRACED_2D_FFMPEG_PRESET": "fast",
            "UNTRACED_2D_FFMPEG_CRF": "24",
        }, clear=True):
            self.assertEqual(
                _ffmpeg_encoding_options(),
                ["-preset", "fast", "-crf", "24", "-tune", "animation", "-threads", "0"],
            )

    def test_invalid_crf_uses_documented_default(self):
        with patch.dict(os.environ, {
            "UNTRACED_2D_FFMPEG_PRESET": "ultrafast",
            "UNTRACED_2D_FFMPEG_CRF": "not-a-number",
        }, clear=True):
            self.assertEqual(
                _ffmpeg_encoding_options(),
                ["-preset", "ultrafast", "-crf", "23", "-tune", "animation", "-threads", "0"],
            )

    def test_rejects_unsafe_preset_and_clamps_quality_range(self):
        with patch.dict(os.environ, {
            "UNTRACED_2D_FFMPEG_PRESET": "placebo;rm -rf /",
            "UNTRACED_2D_FFMPEG_CRF": "99",
        }, clear=True):
            self.assertEqual(
                _ffmpeg_encoding_options(),
                ["-preset", "veryfast", "-crf", "28", "-tune", "animation", "-threads", "0"],
            )


if __name__ == "__main__":
    unittest.main()
