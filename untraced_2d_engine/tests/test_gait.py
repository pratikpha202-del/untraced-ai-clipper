import unittest
from untraced_2d_engine.gait import GaitError, sample_gait

class ProceduralGaitTests(unittest.TestCase):
    def sample(self, t):
        return sample_gait(t, root_x=100 + 60*t, ground_y=300, speed=60,
                           period=1, stride_length=60, foot_lift=20,
                           stance_fraction=0.6)

    def test_stance_foot_is_world_locked(self):
        a, b = self.sample(0.1)["left_leg"], self.sample(0.4)["left_leg"]
        self.assertTrue(a["stance"] and b["stance"])
        self.assertAlmostEqual(a["foot_x"], b["foot_x"], places=7)
        self.assertEqual(a["foot_y"], 300)
        self.assertEqual(b["foot_y"], 300)

    def test_swing_foot_lifts(self):
        foot = self.sample(0.8)["left_leg"]
        self.assertFalse(foot["stance"])
        self.assertGreater(foot["foot_lift"], 0)
        self.assertLess(foot["foot_y"], 300)

    def test_legs_are_half_cycle_out_of_phase(self):
        pose = self.sample(0.1)
        self.assertNotEqual(pose["left_leg"]["stance"], pose["right_leg"]["stance"])

    def test_arm_swing_is_opposed(self):
        pose = self.sample(0.2)
        self.assertAlmostEqual(pose["left_arm_rotation"], -pose["right_arm_rotation"])

    def test_invalid_parameters_are_rejected(self):
        with self.assertRaises(GaitError):
            sample_gait(0, root_x=0, ground_y=0, speed=1, period=0)
        with self.assertRaises(GaitError):
            sample_gait(0, root_x=0, ground_y=0, speed=1, stance_fraction=1)
        with self.assertRaises(GaitError):
            sample_gait(float("nan"), root_x=0, ground_y=0, speed=1)

if __name__ == "__main__":
    unittest.main()
