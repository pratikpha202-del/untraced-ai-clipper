import tempfile
import unittest
from pathlib import Path
from PIL import Image
from untraced_2d_engine.examples.build_demo import background, character
from untraced_2d_engine.engine import render_project
import json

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
                with Image.open(Path(temp)/"rainy_city_night.png") as image:
                    self.assertEqual(image.size, (540,960))
                for mood in ("neutral", "sad", "surprised"):
                    with Image.open(Path(temp)/f"character_{mood}.png") as image:
                        self.assertEqual(image.mode, "RGBA")
                        self.assertEqual(image.size, (360,720))
                project = {"fps": 2, "scenes": [
                    {"duration": 1.7, "background": "rainy_city_night.png", "sprites": [
                        {"asset": "character_neutral.png", "x": 540, "y": 700,
                         "keyframes": [{"time": 0, "x": 520}, {"time": 1.7, "x": 560}]}
                    ]},
                    {"duration": 1.7, "background": "rainy_city_night.png", "sprites": [
                        {"asset": "character_sad.png", "x": 540, "y": 700}
                    ]},
                    {"duration": 1.6, "background": "rainy_city_night.png", "sprites": [
                        {"asset": "character_surprised.png", "x": 540, "y": 700}
                    ]}
                ]}
                project_file = Path(temp)/"project.json"
                project_file.write_text(json.dumps(project), encoding="utf-8")
                result = render_project(project_file, Path(temp)/"frames", aspect="4:5", fps=2)
                self.assertEqual(result["frames"], 10)
                self.assertEqual(result["duration"], 5.0)
                self.assertTrue((Path(temp)/"frames"/"frame_000009.png").is_file())
            finally:
                demo.ASSETS = original

if __name__ == "__main__": unittest.main()
