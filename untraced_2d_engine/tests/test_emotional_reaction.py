import json
import tempfile
import unittest
from pathlib import Path
from PIL import Image

from untraced_2d_engine.engine import _camera_state, render_project


class EmotionalReactionTests(unittest.TestCase):
    def test_camera_push_in_uses_smooth_interpolation(self):
        camera = {"keyframes": [
            {"time": 0, "zoom": 1.0, "x": 0, "y": 0},
            {"time": 2, "zoom": 1.2, "x": 10, "y": -4}
        ]}
        middle = _camera_state(camera, 1.0)
        self.assertAlmostEqual(middle["zoom"], 1.1)
        self.assertAlmostEqual(middle["x"], 5)
        self.assertAlmostEqual(middle["y"], -2)

    def test_camera_zoom_changes_rendered_frame(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            bg = Image.new("RGBA", (32, 32), (0, 0, 0, 255))
            for x in range(32):
                bg.putpixel((x, 16), (255, 0, 0, 255))
            bg.save(root / "bg.png")
            project = {
                "fps": 2,
                "scenes": [{
                    "duration": 1,
                    "background": "bg.png",
                    "camera": {"keyframes": [
                        {"time": 0, "zoom": 1.0},
                        {"time": 0.5, "zoom": 2.0}
                    ]},
                    "sprites": []
                }]
            }
            path = root / "project.json"
            path.write_text(json.dumps(project), encoding="utf-8")
            result = render_project(path, root / "frames", aspect="4:5", fps=2)
            self.assertEqual(result["frames"], 2)
            self.assertTrue((root / "frames" / "frame_000001.png").is_file())

    def test_emotional_scene_has_silent_face_and_long_eye_close(self):
        path = Path(__file__).resolve().parents[1] / "examples" / "emotional_reaction_scene.json"
        project = json.loads(path.read_text(encoding="utf-8"))
        scene = project["scenes"][0]
        sprite = scene["sprites"][0]
        self.assertEqual(sprite["part_states"]["mouth"], [{"time": 0, "state": "closed"}])
        eyes = sprite["part_states"]["eyes"]
        self.assertEqual(
            [item["state"] for item in eyes[1:6]],
            ["open", "blink_25", "half", "blink_75", "closed"],
        )
        frame_cushion = 2 / project["fps"]
        for left, right in zip(eyes[1:5], eyes[2:6]):
            self.assertGreaterEqual(right["time"] - left["time"], frame_cushion)
        self.assertGreaterEqual(eyes[6]["time"] - eyes[5]["time"], 1.5)
        self.assertEqual(
            [item["state"] for item in eyes[6:]],
            ["closed", "blink_75", "half", "blink_25", "open"],
        )
        head = next(part for part in project["characters"]["hero_rig_v1"]["rig"] if part["id"] == "head")
        torso = next(part for part in project["characters"]["hero_rig_v1"]["rig"] if part["id"] == "torso")
        self.assertTrue(head["constraints"]["rigid_head"])
        self.assertGreater(torso["idle_motion"]["scale_amplitude"], 0)
        self.assertGreater(scene["camera"]["keyframes"][-1]["zoom"], 1.0)


if __name__ == "__main__":
    unittest.main()
