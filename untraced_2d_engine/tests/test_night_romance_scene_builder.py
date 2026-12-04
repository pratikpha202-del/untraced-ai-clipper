import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from untraced_2d_engine.engine import render_project
from untraced_2d_engine.examples.build_night_texting_scene import build_night_project


class NightRomanceSceneBuilderTests(unittest.TestCase):
    def test_builds_six_beats_with_exact_48_second_timeline(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            project_path = build_night_project(root)
            project = json.loads(project_path.read_text(encoding="utf-8"))
            self.assertEqual(project["aspect_ratio"], "9:16")
            self.assertEqual(project["fps"], 24)
            self.assertEqual(len(project["scenes"]), 6)
            self.assertAlmostEqual(sum(scene["duration"] for scene in project["scenes"]), 48.0)
            self.assertEqual(set(project["characters"]), {"ayan", "naziya"})
            self.assertTrue((project_path.parent / "assets" / "night_romance_48s" / "phone.png").is_file())
            for scene in project["scenes"]:
                phone_props = [sprite for sprite in scene["sprites"] if sprite["id"].endswith("_phone")]
                self.assertEqual(len(phone_props), len(scene["character_ids"]))

    def test_split_screen_keeps_both_characters_inside_locked_panels(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            project_path = build_night_project(root)
            project = json.loads(project_path.read_text(encoding="utf-8"))
            for scene in project["scenes"][4:]:
                self.assertEqual(scene["camera"]["zoom"], 1.0)
                self.assertEqual(scene["camera"]["keyframes"][-1]["y"], 0)
                sprites = {sprite["character_id"]: sprite for sprite in scene["sprites"] if "character_id" in sprite}
                self.assertLess(sprites["ayan"]["y"], 940)
                self.assertGreater(sprites["naziya"]["y"], 980)
                self.assertLess(sprites["naziya"]["y"], 1860)

    def test_renders_all_scenes_and_face_states_at_low_test_fps(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            project_path = build_night_project(root)
            output = root / "rendered"
            info = render_project(project_path, output, aspect="9:16", fps=1)
            self.assertEqual(info["frames"], 48)
            self.assertEqual((info["width"], info["height"]), (1080, 1920))
            self.assertEqual(info["duration"], 48.0)
            frame = Image.open(output / "frame_000040.png")
            self.assertEqual(frame.size, (1080, 1920))
            self.assertEqual(frame.mode, "RGBA")


if __name__ == "__main__":
    unittest.main()
