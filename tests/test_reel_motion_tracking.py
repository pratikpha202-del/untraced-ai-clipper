import unittest

from services.reel_motion_tracking import (
    MotionTarget, pose_to_motion_target, smooth_motion_targets,
)


class ReelMotionTrackingTests(unittest.TestCase):
    def test_pose_maps_to_body_anchor_and_scale(self):
        target = pose_to_motion_target(4, {
            "left_shoulder": [0.39, 0.30, 0.9],
            "right_shoulder": [0.61, 0.30, 0.9],
            "left_hip": [0.43, 0.62, 0.9],
            "right_hip": [0.57, 0.62, 0.9],
        })
        self.assertTrue(target.visible)
        self.assertAlmostEqual(target.center_x, 0.5)
        self.assertAlmostEqual(target.center_y, 0.46)
        self.assertAlmostEqual(target.scale, 1.0)

    def test_missing_landmarks_refuse_to_guess(self):
        target = pose_to_motion_target(1, {})
        self.assertFalse(target.visible)
        self.assertEqual(target.confidence, 0.0)

    def test_smoothing_reduces_single_frame_jitter(self):
        targets = [
            MotionTarget(1, 0.4, 0.5, 1.0, 0.0, 0.9, True),
            MotionTarget(2, 0.9, 0.5, 1.0, 0.0, 0.9, True),
            MotionTarget(3, 0.4, 0.5, 1.0, 0.0, 0.9, True),
        ]
        smoothed = smooth_motion_targets(targets, window=3)
        self.assertLess(smoothed[1].center_x, 0.9)
        self.assertAlmostEqual(smoothed[1].center_x, 0.5666666667)

    def test_even_window_is_rejected(self):
        with self.assertRaises(ValueError):
            smooth_motion_targets([], window=2)


if __name__ == "__main__":
    unittest.main()
