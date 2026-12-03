import json
import tempfile
import unittest
from pathlib import Path
from PIL import Image

from untraced_2d_engine.engine import render_project
from untraced_2d_engine.examples.build_rig_demo import main as build_rig


EXAMPLES = Path(__file__).parents[2] / "untraced_2d_engine" / "examples"


class RigArtworkTests(unittest.TestCase):
    def test_generator_creates_independent_transparent_character_layers(self):
        parts = build_rig()
        self.assertEqual({part["id"] for part in parts},
                         {"head", "torso", "left_arm", "right_arm", "left_leg", "right_leg", "eyes", "mouth"})
        for part in parts:
            image = Image.open(EXAMPLES / part["asset"]).convert("RGBA")
            self.assertIsNotNone(image.getchannel("A").getbbox())
            self.assertLess(image.width, 1080)
            self.assertLess(image.height, 2160)

    def test_rig_project_renders_multiple_frames(self):
        build_rig()
        project = json.loads((EXAMPLES / "rig_project.json").read_text(encoding="utf-8"))
        # Reuse the existing generated background from the demo artwork generator.
        from untraced_2d_engine.examples.build_demo import background
        background()
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "frames"
            result = render_project(EXAMPLES / "rig_project.json", output,
                                    aspect="9:16", fps=4)
            self.assertEqual((result["width"], result["height"]), (1080, 1920))
            self.assertGreater(result["frames"], 10)
            self.assertTrue((output / "frame_000000.png").is_file())


if __name__ == "__main__":
    unittest.main()
