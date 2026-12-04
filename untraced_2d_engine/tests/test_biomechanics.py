import math
import unittest

from untraced_2d_engine.biomechanics import (
    biomechanical_walk_keyframes, damped_spring_step, solve_two_bone_ik, support_margin,
)


class BiomechanicsTests(unittest.TestCase):
    def test_two_bone_ik_reaches_target_within_limb_lengths(self):
        hip = (0.0, 0.0)
        target = (5.0, 6.0)
        knee, reachable_target, _, _ = solve_two_bone_ik(hip, target, 7.0, 6.0)
        self.assertAlmostEqual(math.dist(hip, knee), 7.0, places=5)
        self.assertAlmostEqual(math.dist(knee, reachable_target), 6.0, places=5)

    def test_two_bone_ik_clamps_unreachable_target(self):
        hip = (0.0, 0.0)
        target = (100.0, 0.0)
        knee, reachable_target, _, _ = solve_two_bone_ik(hip, target, 7.0, 6.0)
        self.assertAlmostEqual(math.dist(hip, reachable_target), 13.0, places=4)
        self.assertAlmostEqual(math.dist(hip, knee), 7.0, places=4)
        self.assertAlmostEqual(math.dist(knee, reachable_target), 6.0, places=4)

    def test_support_margin_reports_balance(self):
        self.assertGreater(support_margin((5.0, 2.0), 0.0, 10.0), 0)
        self.assertLess(support_margin((12.0, 2.0), 0.0, 10.0), 0)

    def test_spring_damper_moves_toward_target_without_nonfinite_values(self):
        position, velocity = 0.0, 0.0
        for _ in range(20):
            position, velocity = damped_spring_step(position, velocity, 10.0, 1/60)
        self.assertGreater(position, 0)
        self.assertLess(position, 10.5)
        self.assertTrue(math.isfinite(velocity))

    def test_gait_has_stride_bounce_and_counter_rotation(self):
        frames = biomechanical_walk_keyframes(100, 700, 3.0, "walk")
        self.assertGreater(len(frames), 10)
        self.assertGreater(frames[-1]["x"], frames[0]["x"])
        self.assertGreater(max(frame["rotation"] for frame in frames),
                           min(frame["rotation"] for frame in frames))
        self.assertGreater(max(frame["y"] for frame in frames),
                           min(frame["y"] for frame in frames))


if __name__ == "__main__":
    unittest.main()
