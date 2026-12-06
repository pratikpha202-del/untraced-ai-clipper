import tempfile
import unittest
from pathlib import Path

from PIL import Image

from untraced_2d_engine.anatomy import build_anatomical_rig, physiology_part_motion


class AnatomyPhysiologyTests(unittest.TestCase):
    def test_rig_has_separate_anatomical_parts_with_valid_rgba_assets(self):
        with tempfile.TemporaryDirectory() as temp:
            rig = build_anatomical_rig(Path(temp), "hero", "traveler in jacket")
            ids = {part["id"] for part in rig}
            self.assertTrue({"torso", "neck", "head", "hair", "brows", "eyes", "nose",
                             "eyelids", "mouth", "left_upper_arm", "left_forearm",
                             "left_thigh", "left_shin", "left_foot"} <= ids)
            parts = {part["id"]: part for part in rig}
            self.assertTrue(parts["head"]["constraints"]["rigid_head"])
            self.assertGreater(parts["torso"]["idle_motion"]["scale_amplitude"], 0)
            self.assertEqual(parts["hair"]["idle_motion"]["rotation_amplitude"], 0)
            self.assertEqual(parts["hair"]["y"], -116)
            self.assertEqual(set(parts["eyelids"]["states"]), {"open", "half", "closed"})
            self.assertEqual(parts["brows"]["parent"], "head")
            self.assertEqual(parts["nose"]["parent"], "head")
            self.assertEqual(parts["neck"]["parent"], "torso")
            self.assertEqual(parts["head"]["constraints"]["max_rotation_degrees"], 2)
            # The head must have a continuous temple/cheek silhouette, not detached ear-like lobes.
            with Image.open(Path(temp) / parts["head"]["asset"]) as head_image:
                self.assertEqual(head_image.getpixel((8, 100))[3], 0)
                self.assertEqual(head_image.getpixel((151, 100))[3], 0)
            # The hair remains rigidly anchored to the head until a deformation rig exists.
            self.assertEqual(parts["hair"]["idle_motion"]["rotation_amplitude"], 0)
            # Face details must be distinct authored layers, not painted onto a single oval.
            self.assertNotEqual(parts["eyes"]["asset"], parts["nose"]["asset"])
            self.assertNotEqual(parts["brows"]["asset"], parts["mouth"]["asset"])
            for part in rig:
                with Image.open(Path(temp) / part["asset"]) as image:
                    self.assertEqual(image.mode, "RGBA")
                self.assertIn("pivot", part)

    def test_walk_uses_antagonistic_arm_and_leg_swing(self):
        motion = physiology_part_motion(2.0, "walk forward", "neutral", fps=12)
        left_arm = motion["left_upper_arm"]["keyframes"]
        right_arm = motion["right_upper_arm"]["keyframes"]
        left_leg = motion["left_thigh"]["keyframes"]
        right_leg = motion["right_thigh"]["keyframes"]
        self.assertGreater(max(k["rotation"] for k in left_arm), 0)
        self.assertLess(min(k["rotation"] for k in right_arm), 0)
        self.assertNotEqual(left_leg[5]["rotation"], right_leg[5]["rotation"])

    def test_breathing_and_blink_channels_are_generated(self):
        motion = physiology_part_motion(6.0, "stand still", "afraid", fps=12)
        torso = motion["torso"]["keyframes"]
        eyelids = motion["eyelids"]["states"]
        self.assertGreater(max(k["scale"] for k in torso), min(k["scale"] for k in torso))
        self.assertEqual([item["state"] for item in eyelids[1:5]],
                         ["half", "closed", "half", "open"])
        self.assertAlmostEqual(eyelids[2]["time"] - eyelids[1]["time"], 2 / 12, places=4)
        self.assertAlmostEqual(eyelids[3]["time"] - eyelids[2]["time"], 2 / 12, places=4)

    def test_native_60_fps_motion_is_supported_and_frame_aware(self):
        # A neutral blink is scheduled every 4.2 seconds, so use a clip long
        # enough to contain one complete blink rather than indexing a missing state.
        motion = physiology_part_motion(5.0, "walk forward", "neutral", fps=60)
        self.assertEqual(len(motion["left_upper_arm"]["keyframes"]), 301)
        self.assertAlmostEqual(motion["left_upper_arm"]["keyframes"][-1]["time"], 5.0)
        self.assertAlmostEqual(
            motion["eyelids"]["states"][2]["time"] - motion["eyelids"]["states"][1]["time"],
            2.0 / 60.0,
            places=5,
        )

    def test_fps_above_native_60_is_rejected(self):
        with self.assertRaises(ValueError):
            physiology_part_motion(2.0, "walk forward", "neutral", fps=61)


if __name__ == "__main__":
    unittest.main()
