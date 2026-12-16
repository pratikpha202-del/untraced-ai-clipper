import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from services.video_renderer import aspect_dimensions, build_video_filter


class AspectDimensionsTests(unittest.TestCase):
    def test_all_social_formats_have_expected_canvas(self):
        self.assertEqual(aspect_dimensions("9:16"), (1080, 1920))
        self.assertEqual(aspect_dimensions("16:9"), (1920, 1080))
        self.assertEqual(aspect_dimensions("4:5"), (1080, 1350))

    def test_unknown_aspect_is_rejected(self):
        with self.assertRaises(ValueError):
            aspect_dimensions("1:1")

    def test_canvas_is_filled_by_cover_crop_without_bars_or_empty_margins(self):
        for aspect in ("9:16", "16:9", "4:5"):
            width, height = aspect_dimensions(aspect)
            video_filter = build_video_filter(width, height)
            self.assertIn("force_original_aspect_ratio=increase", video_filter)
            self.assertIn(f"crop={width}:{height}", video_filter)
            self.assertNotIn("pad=", video_filter)
            self.assertNotIn("boxblur", video_filter)
            self.assertNotIn("overlay=", video_filter)

    def test_video_filter_applies_subtle_motion_and_vignette(self):
        video_filter = build_video_filter(1920, 1080)
        self.assertIn("zoompan=", video_filter)
        self.assertIn("vignette=", video_filter)
        self.assertIn("fps=24", video_filter)

    def test_invalid_canvas_dimensions_are_rejected(self):
        with self.assertRaises(ValueError):
            build_video_filter(0, 1920)


if __name__ == "__main__":
    unittest.main()
