import unittest

from untraced_2d_engine.engine import EngineError, _apply_gait_to_rig


class GaitRendererIntegrationTests(unittest.TestCase):
    def chains(self):
        return [
            {"id": "left_foot", "target": {"space": "world", "x": 0, "y": 0}},
            {"id": "right_foot", "target": {"space": "world", "x": 0, "y": 0}},
            {"id": "left_arm", "target": {"space": "world", "x": 0, "y": 0}},
        ]

    def sprite(self, time):
        return {
            "gait": {
                "speed": 60, "ground_y": 300, "period": 1,
                "stride_length": 60, "foot_lift": 20,
                "stance_fraction": 0.6,
                "left_foot_chain": "left_foot",
                "right_foot_chain": "right_foot",
                "left_arm_part": "upper_arm_l",
                "right_arm_part": "upper_arm_r",
            }
        }

    def sample(self, time):
        root = {"x": 100 + 60 * time, "y": 200, "scale": 1,
                "rotation": 0, "opacity": 1}
        return _apply_gait_to_rig(
            self.sprite(time), time, root, {}, self.chains()
        )

    def test_planted_foot_target_is_world_locked_while_root_moves(self):
        _, _, chains_a = self.sample(0.1)
        _, _, chains_b = self.sample(0.4)
        left_a = next(c for c in chains_a if c["id"] == "left_foot")["target"]
        left_b = next(c for c in chains_b if c["id"] == "left_foot")["target"]
        self.assertAlmostEqual(left_a["x"], left_b["x"], places=7)
        self.assertEqual(left_a["y"], 300)
        self.assertEqual(left_b["y"], 300)

    def test_swing_foot_receives_lifted_world_target(self):
        _, _, chains = self.sample(0.8)
        left = next(c for c in chains if c["id"] == "left_foot")["target"]
        self.assertLess(left["y"], 300)

    def test_pelvis_bob_and_opposed_arm_swing_are_applied(self):
        root, motions, _ = self.sample(0.2)
        self.assertGreater(root["y"], 200)
        self.assertAlmostEqual(
            motions["upper_arm_l"]["rotation"],
            -motions["upper_arm_r"]["rotation"],
        )

    def test_missing_or_duplicate_foot_chain_is_rejected(self):
        spec = dict(self.sprite(0)["gait"])
        spec["left_foot_chain"] = "missing"
        with self.assertRaises(EngineError):
            _apply_gait_to_rig({"gait": spec}, 0,
                {"x": 0, "y": 0, "scale": 1, "rotation": 0, "opacity": 1},
                {}, self.chains())
        spec["left_foot_chain"] = "left_foot"
        spec["right_foot_chain"] = "left_foot"
        with self.assertRaises(EngineError):
            _apply_gait_to_rig({"gait": spec}, 0,
                {"x": 0, "y": 0, "scale": 1, "rotation": 0, "opacity": 1},
                {}, self.chains())

    def test_legacy_sprite_without_gait_is_unchanged(self):
        root = {"x": 12, "y": 34, "scale": 1, "rotation": 0, "opacity": 1}
        motions = {"torso": {"rotation": 3}}
        returned = _apply_gait_to_rig({}, 0, root, motions, None)
        self.assertEqual(returned, (root, motions, None))


if __name__ == "__main__":
    unittest.main()
