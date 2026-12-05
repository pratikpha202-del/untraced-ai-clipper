import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from brand_end_card import SIZES, create_brand_end_card


class BrandEndCardTests(unittest.TestCase):
    def test_creates_distinct_landscape_and_vertical_brand_cards(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            landscape = create_brand_end_card(root / "landscape.png", "16:9")
            vertical = create_brand_end_card(root / "vertical.png", "9:16")
            from PIL import Image
            with Image.open(landscape) as image:
                self.assertEqual(image.size, SIZES["16:9"])
            with Image.open(vertical) as image:
                self.assertEqual(image.size, SIZES["9:16"])
            self.assertGreater(landscape.stat().st_size, 1000)
            self.assertGreater(vertical.stat().st_size, 1000)

    def test_rejects_unknown_aspect(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "Unsupported"):
                create_brand_end_card(Path(directory) / "bad.png", "1:1")


if __name__ == "__main__":
    unittest.main()
