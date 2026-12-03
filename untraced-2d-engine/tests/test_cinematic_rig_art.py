import json
import tempfile
import unittest
from pathlib import Path
from PIL import Image

import untraced_2d_engine.examples.build_rig_demo as builder


class CinematicRigArtworkTests(unittest.TestCase):
    def test_rig_layers_are_supersampled_detailed_and_transparent(self):
        with tempfile.TemporaryDirectory() as temp:
            original = builder.ASSETS
            builder.ASSETS = Path(temp)
            try:
                parts = builder.main()
                self.assertEqual(len(parts), 8)
                self.assertEqual({part['id'] for part in parts[-2:]}, {'eyes', 'mouth'})
                self.assertEqual(set(parts[-1]['states']), {'closed', 'open'})
                for part in parts:
                    image = Image.open(Path(temp) / Path(part["asset"]).name).convert("RGBA")
                    self.assertGreaterEqual(image.width, 3 * 20)
                    minimum_height = 15 if part["id"] in {"eyes", "mouth"} else 3 * 20
                    self.assertGreaterEqual(image.height, minimum_height)
                    alpha = image.getchannel("A")
                    self.assertIsNotNone(alpha.getbbox())
                    self.assertEqual(alpha.getextrema()[1], 255)
                    colors = image.getcolors(maxcolors=1_000_000)
                    self.assertIsNotNone(colors)
                    minimum_colors = 2 if part["id"] in {"eyes", "mouth"} else 5
                    self.assertGreaterEqual(len(colors), minimum_colors)
            finally:
                builder.ASSETS = original

    def test_rig_project_uses_supersampled_asset_scale_and_pivots(self):
        project = json.loads((Path(builder.ROOT) / "rig_project.json").read_text(encoding="utf-8"))
        character = project["characters"]["hero_rig_v1"]
        self.assertEqual(character["art_scale"], 3)
        for scene in project["scenes"]:
            for sprite in scene["sprites"]:
                self.assertAlmostEqual(sprite["scale"], 1.25 / 3, places=6)
        for part in character["rig"]:
            if "pivot" in part:
                self.assertTrue(all(value >= 0 for value in part["pivot"]))


if __name__ == "__main__":
    unittest.main()
