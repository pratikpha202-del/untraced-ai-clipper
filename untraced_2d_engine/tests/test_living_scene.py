import json
import tempfile
import unittest
from pathlib import Path
from PIL import Image

from untraced_2d_engine.engine import _active_part_asset, _active_part_transition, _scene_background
from untraced_2d_engine.lipsync import rms_to_mouth_timeline


class LivingImageSceneTests(unittest.TestCase):
    def test_timed_eye_and_mouth_states_resolve_without_changing_character_assets(self):
        part = {"asset": "mouth_closed.png", "states": {
            "closed": "mouth_closed.png", "open": "mouth_open.png"
        }}
        sprite = {"part_states": {"mouth": [
            {"time": 0, "state": "closed"}, {"time": 0.2, "state": "open"}
        ]}}
        self.assertEqual(_active_part_asset(part, sprite, "mouth", 0.1), "mouth_closed.png")
        self.assertEqual(_active_part_asset(part, sprite, "mouth", 0.3), "mouth_open.png")

    def test_eyes_auto_blink_every_3_6_seconds_and_return_to_open(self):
        part = {"asset": "eyes_open.png", "states": {
            "open": "eyes_open.png", "closed": "eyes_closed.png"
        }}
        sprite = {}
        self.assertEqual(_active_part_asset(part, sprite, "eyes", 1.0), "eyes_open.png")
        self.assertEqual(_active_part_asset(part, sprite, "eyes", 3.6), "eyes_closed.png")
        self.assertEqual(_active_part_asset(part, sprite, "eyes", 3.8), "eyes_open.png")
        self.assertIsNotNone(_active_part_transition(part, sprite, "eyes", 3.6))

    def test_authored_eye_track_overrides_automatic_blink(self):
        part = {"asset": "eyes_open.png", "states": {
            "open": "eyes_open.png", "closed": "eyes_closed.png"
        }}
        sprite = {"part_states": {"eyes": [{"time": 0, "state": "open"}]}}
        self.assertEqual(_active_part_asset(part, sprite, "eyes", 3.6), "eyes_open.png")

    def test_auto_blink_can_be_disabled_for_eye_rig(self):
        part = {"asset": "eyes_open.png", "auto_blink": False, "states": {
            "open": "eyes_open.png", "closed": "eyes_closed.png"
        }}
        self.assertEqual(_active_part_asset(part, {}, "eyes", 3.6), "eyes_open.png")

    def test_torso_gets_subtle_default_breathing_unless_disabled(self):
        from untraced_2d_engine.engine import _resolve_rig_transforms
        root = {"x": 100.0, "y": 100.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}
        rig = [{"id": "torso", "asset": "torso.png", "x": 0, "y": 0}]
        at_rest = _resolve_rig_transforms(rig, {}, 0.0, root)["torso"]["y"]
        breathing = _resolve_rig_transforms(rig, {}, 1.0, root)["torso"]["y"]
        self.assertAlmostEqual(at_rest, 100.0)
        self.assertGreater(breathing - at_rest, 2.0)
        disabled = [{"id": "torso", "asset": "torso.png", "x": 0, "y": 0, "auto_breathe": False}]
        still = _resolve_rig_transforms(disabled, {}, 1.0, root)["torso"]["y"]
        self.assertAlmostEqual(still, 100.0)

    def test_living_scene_example_has_layered_background_weather_and_locked_face_rig(self):
        path = Path(__file__).resolve().parents[1] / "examples" / "living_image_scene.json"
        project = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(len(project["scenes"]), 1)
        scene = project["scenes"][0]
        self.assertAlmostEqual(scene["duration"], 5.5)
        self.assertGreaterEqual(len(scene["background_layers"]), 3)
        self.assertGreater(scene["effects"]["rain"]["count"], 0)
        character = project["characters"]["hero_rig_v1"]
        self.assertTrue(character["identity_lock"])
        parts = {part["id"]: part for part in character["rig"]}
        self.assertIn("open", parts["mouth"]["states"])
        self.assertIn("closed", parts["eyes"]["states"])
        self.assertIn("mouth", scene["sprites"][0]["part_states"])
        # Facial overlays must sit on the face, not above the head silhouette.
        self.assertAlmostEqual(parts["eyes"]["y"], -222)
        self.assertAlmostEqual(parts["mouth"]["y"], -170)


    def test_audio_amplitude_generates_mouth_open_close_keyframes(self):
        samples = ([0] * 200) + ([12000] * 300) + ([0] * 200)
        timeline = rms_to_mouth_timeline(samples, sample_rate=1000, fps=10, threshold=0.018)
        self.assertEqual(timeline[0], {"time": 0.0, "state": "closed"})
        self.assertEqual(timeline[1], {"time": 0.2, "state": "open"})
        self.assertEqual(timeline[2], {"time": 0.5, "state": "closed"})

    def test_audio_amplitude_selects_closed_half_and_open_mouth_states(self):
        samples = ([0] * 100) + ([1311] * 100) + ([9830] * 100) + ([0] * 100)
        timeline = rms_to_mouth_timeline(
            samples, sample_rate=1000, fps=10, threshold=0.018,
            medium_state="half", open_threshold=0.08,
        )
        self.assertEqual(timeline, [
            {"time": 0.0, "state": "closed"},
            {"time": 0.1, "state": "half"},
            {"time": 0.2, "state": "open"},
            {"time": 0.3, "state": "closed"},
        ])

    def test_audio_lipsync_can_keep_legacy_binary_mode(self):
        samples = ([0] * 100) + ([1311] * 100) + ([9830] * 100)
        timeline = rms_to_mouth_timeline(
            samples, sample_rate=1000, fps=10, threshold=0.018,
            medium_state=None,
        )
        self.assertEqual(timeline, [
            {"time": 0.0, "state": "closed"},
            {"time": 0.1, "state": "open"},
        ])

    def test_rain_and_parallax_are_animated_deterministically(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            Image.new("RGBA", (108, 192), (8, 12, 24, 255)).save(root / "sky.png")
            Image.new("RGBA", (108, 192), (0, 0, 0, 0)).save(root / "city.png")
            scene = {
                "background_layers": [
                    {"asset": "sky.png", "depth": 0},
                    {"asset": "city.png", "depth": 1}
                ],
                "camera": {"parallax_pixels": 8},
                "effects": {"rain": {"count": 30, "speed": 40, "seed": 9}}
            }
            first = _scene_background(scene, root, (108, 192), 0, 0)
            same = _scene_background(scene, root, (108, 192), 0, 0)
            later = _scene_background(scene, root, (108, 192), 1, 24)
            self.assertEqual(first.tobytes(), same.tobytes())
            self.assertNotEqual(first.tobytes(), later.tobytes())


if __name__ == "__main__":
    unittest.main()
