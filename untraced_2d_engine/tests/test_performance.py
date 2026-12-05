import unittest

from untraced_2d_engine.engine import _resolve_rig_transforms
from untraced_2d_engine.performance import PerformanceError, sample_performance_pose


class PerformancePoseTests(unittest.TestCase):
    def setUp(self):
        self.rig = [
            {"id": "torso", "role": "torso", "x": 0, "y": 0, "scale": 1,
             "rotation": 0, "opacity": 1},
            {"id": "head", "role": "head", "parent": "torso", "x": 0, "y": -40,
             "scale": 1, "rotation": 0, "opacity": 1},
            {"id": "left_arm", "role": "left_upper_arm", "parent": "torso",
             "x": -22, "y": -20, "scale": 1, "rotation": 0, "opacity": 1},
            {"id": "right_arm", "role": "right_upper_arm", "parent": "torso",
             "x": 22, "y": -20, "scale": 1, "rotation": 0, "opacity": 1},
            {"id": "left_leg", "role": "left_thigh", "parent": "torso",
             "x": -10, "y": 35, "scale": 1, "rotation": 0, "opacity": 1},
            {"id": "right_leg", "role": "right_thigh", "parent": "torso",
             "x": 10, "y": 35, "scale": 1, "rotation": 0, "opacity": 1},
        ]

    def test_walk_generates_opposing_arm_and_leg_motion(self):
        pose = sample_performance_pose({"action": "walk"}, self.rig, 0.15)
        self.assertIn("left_arm", pose)
        self.assertIn("right_arm", pose)
        self.assertIn("left_leg", pose)
        self.assertIn("right_leg", pose)
        self.assertNotEqual(pose["left_arm"]["rotation"], pose["right_arm"]["rotation"])

    def test_wave_generates_arm_acting(self):
        pose = sample_performance_pose({"action": "wave"}, self.rig, 0.2)
        self.assertLess(pose["right_arm"]["rotation"], 0)

    def test_performance_offsets_are_applied_before_hierarchy_resolution(self):
        root = {"x": 100, "y": 100, "scale": 1, "rotation": 0, "opacity": 1}
        baseline = _resolve_rig_transforms(self.rig, {}, 0, root)
        posed = _resolve_rig_transforms(
            self.rig, {}, 0, root,
            {"torso": {"rotation": 20}, "left_arm": {"rotation": 15}},
        )
        self.assertNotEqual(baseline["head"]["x"], posed["head"]["x"])
        self.assertNotEqual(baseline["left_arm"]["rotation"], posed["left_arm"]["rotation"])

    def test_unknown_action_and_invalid_intensity_are_rejected(self):
        with self.assertRaisesRegex(PerformanceError, "unsupported"):
            sample_performance_pose({"action": "teleport"}, self.rig, 0)
        with self.assertRaisesRegex(PerformanceError, "intensity"):
            sample_performance_pose({"action": "idle", "intensity": 2}, self.rig, 0)

    def test_pose_sampling_is_deterministic(self):
        request = {"action": "run", "speed": 1.2, "intensity": 0.8}
        self.assertEqual(
            sample_performance_pose(request, self.rig, 0.75),
            sample_performance_pose(request, self.rig, 0.75),
        )


if __name__ == "__main__":
    unittest.main()
