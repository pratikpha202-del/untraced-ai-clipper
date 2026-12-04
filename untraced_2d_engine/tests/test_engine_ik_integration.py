import unittest

from untraced_2d_engine.engine import _apply_rig_ik, _resolve_rig_transforms


class RendererIKIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.rig = [
            {"id": "shoulder", "asset": "shoulder.png", "x": 100, "y": 100},
            {"id": "upper_arm", "asset": "upper.png", "parent": "shoulder", "x": 0, "y": 0},
            {"id": "forearm", "asset": "forearm.png", "parent": "upper_arm", "x": 0, "y": 0},
        ]
        self.chain = {
            "id": "right_arm", "root_part": "shoulder",
            "upper_part": "upper_arm", "lower_part": "forearm",
            "upper_length": 60, "lower_length": 40,
            "bend_direction": 1,
            "target": {"space": "world", "x": 150, "y": 150},
        }
        self.root_state = {
            "x": 0.0, "y": 0.0, "scale": 1.0,
            "rotation": 0.0, "opacity": 1.0,
        }

    def test_renderer_positions_elbow_and_hand_at_solved_points(self):
        motions = _apply_rig_ik(
            self.rig, {}, 0.0, self.root_state, [self.chain],
        )
        transforms = _resolve_rig_transforms(self.rig, motions, 0.0, self.root_state)
        shoulder = transforms["shoulder"]
        elbow = transforms["upper_arm"]
        hand = transforms["forearm"]
        self.assertAlmostEqual(shoulder["x"], 100.0, places=6)
        self.assertAlmostEqual(shoulder["y"], 100.0, places=6)
        self.assertAlmostEqual(((elbow["x"]-100)**2 + (elbow["y"]-100)**2)**0.5, 60.0, places=5)
        self.assertAlmostEqual(((hand["x"]-elbow["x"])**2 + (hand["y"]-elbow["y"])**2)**0.5, 40.0, places=5)
        self.assertAlmostEqual(hand["x"], 150.0, places=5)
        self.assertAlmostEqual(hand["y"], 150.0, places=5)

    def test_root_local_target_respects_root_rotation_and_scale(self):
        rig = [
            {"id": "root", "asset": "root.png", "x": 20, "y": 30},
            {"id": "upper", "asset": "upper.png", "parent": "root", "x": 0, "y": 0},
            {"id": "lower", "asset": "lower.png", "parent": "upper", "x": 0, "y": 0},
        ]
        chain = {
            "id": "arm", "root_part": "root", "upper_part": "upper",
            "lower_part": "lower", "upper_length": 30, "lower_length": 20,
            "target": {"space": "root_local", "x": 25, "y": 0},
        }
        root_state = {"x": 0.0, "y": 0.0, "scale": 2.0,
                      "rotation": 90.0, "opacity": 1.0}
        motions = _apply_rig_ik(rig, {}, 0.0, root_state, [chain])
        transforms = _resolve_rig_transforms(rig, motions, 0.0, root_state)
        self.assertAlmostEqual(transforms["lower"]["x"], -60.0, places=5)
        self.assertAlmostEqual(transforms["lower"]["y"], 90.0, places=5)

    def test_legacy_rig_without_ik_is_unchanged(self):
        original = {"upper_arm": {"rotation": 12}}
        result = _apply_rig_ik(self.rig, original, 0.0, self.root_state, None)
        self.assertEqual(result, original)


if __name__ == "__main__":
    unittest.main()
