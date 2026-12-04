import json
import unittest
from pathlib import Path


class EmotionalReactionSceneRegressionTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).resolve().parents[1] / "examples" / "emotional_reaction_scene.json"
        self.scene = json.loads(path.read_text(encoding="utf-8"))["scenes"][0]
        self.hero = next(sprite for sprite in self.scene["sprites"] if sprite["id"] == "hero")

    def test_bedroom_has_measurable_depth_separated_camera_motion(self):
        camera = self.scene["camera"]
        keys = camera["keyframes"]
        self.assertGreater(abs(keys[-1]["x"] - keys[0]["x"]), 40)
        depths = [layer["depth"] for layer in self.scene["background_layers"]]
        self.assertGreater(max(depths) - min(depths), 0.6)
        self.assertGreaterEqual(camera["parallax_pixels"], 16)
        self.assertLessEqual(abs(keys[-1]["x"]), 50)
        self.assertLessEqual(keys[-1]["zoom"], 1.15)
        light_sources = self.hero["character_lights"]["sources"]
        self.assertLessEqual(max(source["intensity"] for source in light_sources), 0.25)

    def test_face_overlays_follow_head_translation_without_independent_rotation(self):
        motion = self.hero["part_motion"]
        head = motion["head"]["keyframes"]
        eyes = motion["eyes"]["keyframes"]
        mouth = motion["mouth"]["keyframes"]
        self.assertEqual([k["time"] for k in head], [k["time"] for k in eyes])
        self.assertEqual([k["time"] for k in head], [k["time"] for k in mouth])
        self.assertEqual([k["rotation"] for k in head], [0] * len(head))
        head_delta = [k["y"] - head[0]["y"] for k in head]
        self.assertEqual([k["y"] - eyes[0]["y"] for k in eyes], head_delta)
        self.assertEqual([k["y"] - mouth[0]["y"] for k in mouth], head_delta)

    def test_character_and_bedding_have_secondary_motion(self):
        motion = self.hero["part_motion"]
        torso = motion["torso"]["keyframes"]
        self.assertGreater(max(k.get("scale", 1) for k in torso), min(k.get("scale", 1) for k in torso))
        self.assertIn("left_arm", motion)
        self.assertIn("right_arm", motion)
        bed = next(sprite for sprite in self.scene["sprites"] if sprite["id"] == "bed_foreground")
        self.assertGreater(max(k["y"] for k in bed["keyframes"]), min(k["y"] for k in bed["keyframes"]))


if __name__ == "__main__":
    unittest.main()
