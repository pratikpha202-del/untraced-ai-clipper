import json
import tempfile
import unittest
from pathlib import Path
from PIL import Image

from untraced_2d_engine.examples.build_ayan_naziya_mall_scene import build_project


class AyanNaziyaMallSceneTests(unittest.TestCase):
    def test_builds_locked_two_character_scene_and_local_assets(self):
        project_path = build_project()
        data = json.loads(project_path.read_text(encoding="utf-8"))
        self.assertEqual(data["fps"], 24)
        self.assertEqual(data["aspect_ratio"], "9:16")
        self.assertEqual(data["characters"]["ayan"]["identity_lock"], True)
        self.assertEqual(data["characters"]["naziya"]["identity_lock"], True)
        self.assertEqual(len(data["scenes"]), 1)
        scene = data["scenes"][0]
        self.assertEqual(scene["duration"], 8.0)
        self.assertEqual(len(scene["sprites"]), 2)
        self.assertEqual(scene["scene_id"] if "scene_id" in scene else scene["id"], "ayan_naziya_mall_shopping")
        for relative in [scene["background"], *[x["asset"] for x in scene["background_layers"]]]:
            self.assertTrue((project_path.parent / relative).is_file())
        for character in data["characters"].values():
            self.assertGreaterEqual(len(character["rig"]), 10)
            for part in character["rig"]:
                asset = project_path.parent / part["asset"]
                self.assertTrue(asset.is_file(), part["id"])
                with Image.open(asset) as image:
                    self.assertEqual(image.mode, "RGBA")
        self.assertEqual(data["scene_metadata"]["character_identity_locks"], ["ayan", "naziya"])

    def test_scene_has_storyboard_beats_and_motion_keyframes(self):
        data = json.loads(build_project().read_text(encoding="utf-8"))
        scene = data["scenes"][0]
        self.assertEqual(len(data["scene_metadata"]["storyboard_beats"]), 4)
        for sprite in scene["sprites"]:
            self.assertGreaterEqual(len(sprite["keyframes"]), 4)
            self.assertIn("head", sprite["part_motion"])
            self.assertIn("eyelids", sprite["part_states"])


if __name__ == "__main__":
    unittest.main()
