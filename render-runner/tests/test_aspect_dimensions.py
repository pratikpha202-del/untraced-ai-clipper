import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from services.video_renderer import aspect_dimensions


class AspectDimensionsTests(unittest.TestCase):
    def test_all_social_formats_have_expected_canvas(self):
        self.assertEqual(aspect_dimensions("9:16"), (1080, 1920))
        self.assertEqual(aspect_dimensions("16:9"), (1920, 1080))
        self.assertEqual(aspect_dimensions("4:5"), (1080, 1350))

    def test_unknown_aspect_is_rejected(self):
        with self.assertRaises(ValueError):
            aspect_dimensions("1:1")


if __name__ == "__main__":
    unittest.main()
