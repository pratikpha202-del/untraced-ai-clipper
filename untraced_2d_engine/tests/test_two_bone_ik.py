import math
import unittest
from untraced_2d_engine.two_bone_ik import IKError, solve_two_bone_ik

class TwoBoneIKTests(unittest.TestCase):
    def test_joint_preserves_both_segment_lengths(self):
        result = solve_two_bone_ik((0, 0), (12, 0), 8, 7)
        self.assertAlmostEqual(math.dist(result.root, result.joint), 8, places=7)
        self.assertAlmostEqual(math.dist(result.joint, result.target), 7, places=7)
        self.assertTrue(result.reachable)

    def test_bend_direction_mirrors_joint(self):
        left = solve_two_bone_ik((0, 0), (10, 0), 8, 6, 1)
        right = solve_two_bone_ik((0, 0), (10, 0), 8, 6, -1)
        self.assertAlmostEqual(left.joint.x, right.joint.x)
        self.assertAlmostEqual(left.joint.y, -right.joint.y)

    def test_unreachable_target_is_clamped(self):
        result = solve_two_bone_ik((0, 0), (30, 0), 8, 7)
        self.assertFalse(result.reachable)
        self.assertAlmostEqual(math.dist(result.root, result.target), 15)

    def test_target_inside_inner_radius_is_clamped(self):
        result = solve_two_bone_ik((0, 0), (0.5, 0), 8, 3)
        self.assertFalse(result.reachable)
        self.assertAlmostEqual(math.dist(result.root, result.target), 5)

    def test_invalid_lengths_and_bend_direction_rejected(self):
        with self.assertRaises(IKError):
            solve_two_bone_ik((0, 0), (1, 1), 0, 2)
        with self.assertRaises(IKError):
            solve_two_bone_ik((0, 0), (1, 1), 2, 2, 0)

if __name__ == "__main__":
    unittest.main()
