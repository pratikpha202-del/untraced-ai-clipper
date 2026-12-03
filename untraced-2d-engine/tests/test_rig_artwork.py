import json
import tempfile
import unittest
from pathlib import Path
from PIL import Image

from untraced_2d_engine.engine import render_project
from untraced_2d_engine.examples.build_rig_demo import main as build_rig


class RigArtworkTests(unittest.TestCase):
    def test_generator_creates_independent_transparent_character_layers(self):
        parts = build_rig()
        self.assertEqual({part["id"] for part in parts},
                         {"head", "torso", "left_arm", "right_arm", "left_leg", "right_leg"})
        for part in parts:
            image = Image.open(Path(__file__).parents[1] / "examples" / part["asset"]).convert("RGBA")
            self.assertIsNotNone(image.getchannel("A").getbbox())
            self.assertLess(image.width, 360)
            self.assertLess(image.height, 720)

    def test_rig_project_renders_multiple_frames(self):
        examples = Path(__file__).parents[1] / "examples"
        build_rig()
        project = json.loads((examples / "rig_project.json").read_text(encoding="utf-8"))
        # Reuse the existing generated background from the demo artwork generator.
        from untraced_2d_engine.examples.build_demo import background
        background()
        with tempfile.TemporaryDirectory() as temp:
            result = render_project(examples / "rig_project.json", Path(temp) / "frames",
                                    aspect="9:16", fps=4)
            self.assertEqual((result["width"], result["height"]), (1080, 1920))
            self.assertGreater(result["frames"], 10)
            self.assertTrue((Path(temp) / "frames" / "frame_000000.png").is_file())


if __name__ == "__main__":
    unittest.main()
