import tempfile
import unittest
from pathlib import Path
from PIL import Image
from untraced_2d_engine.examples.build_demo import background, character

class DemoAssetTests(unittest.TestCase):
    def test_original_background_and_three_expressions_are_generated(self):
        # Redirect output to a temporary directory without writing into the repository.
        import untraced_2d_engine.examples.build_demo as demo
        with tempfile.TemporaryDirectory() as temp:
            original = demo.ASSETS
            demo.ASSETS = Path(temp)
            try:
                demo.ASSETS.mkdir(parents=True, exist_ok=True)
                background()
                for mood in ("neutral", "sad", "surprised"):
                    character(mood)
                self.assertEqual(Image.open(Path(temp)/"rainy_city_night.png").size, (540,960))
                for mood in ("neutral", "sad", "surprised"):
                    image = Image.open(Path(temp)/f"character_{mood}.png")
                    self.assertEqual(image.mode, "RGBA")
                    self.assertEqual(image.size, (360,720))
            finally:
                demo.ASSETS = original

if __name__ == "__main__": unittest.main()
