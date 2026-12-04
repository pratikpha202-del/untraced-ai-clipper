import math
import unittest

from untraced_2d_engine.rig_ik import (
    RigIKError, map_ik_to_local_rotations, solve_rig_ik_chain, validate_ik_chains,
)
from untraced_2d_engine.two_bone_ik import solve_two_bone_ik


class RigIKMappingTests(unittest.TestCase):
    def setUp(self):
        self.rig = [
            {"id": "shoulder", "asset": "shoulder.png"},
            {"id": "upper_arm", "asset": "upper.png", "parent": "shoulder"},
            {"id": "forearm", "asset": "forearm.png", "parent": "upper_arm"},
        ]

    def test_validates_explicit_chain_schema(self):
        chain = {
            "id": "right_arm", "root_part": "shoulder",
            "upper_part": "upper_arm", "lower_part": "forearm",
            "upper_length": 40, "lower_length": 32, "bend_direction": 1,
            "target": {"space": "world", "x": 120, "y": 90},
        }
        self.assertEqual(validate_ik_chains(self.rig, [chain]), [chain])

    def test_rejects_missing_part_and_invalid_geometry(self):
        chain = {
            "id": "arm", "root_part": "missing", "upper_part": "upper_arm",
            "lower_part": "forearm", "upper_length": 40, "lower_length": 32,
            "target": {"space": "world", "x": 10, "y": 20},
        }
        with self.assertRaises(RigIKError):
            validate_ik_chains(self.rig, [chain])
        chain["root_part"] = "shoulder"
        chain["upper_length"] = 0
        with self.assertRaises(RigIKError):
            validate_ik_chains(self.rig, [chain])

    def test_local_rotations_reconstruct_world_segment_directions(self):
        result = solve_two_bone_ik((10, 20), (70, 60), 50, 40, 1)
        mapped = map_ik_to_local_rotations(
            result, parent_world_rotation=30,
            upper_bind_angle=90, lower_bind_angle=-90,
        )
        self.assertAlmostEqual(
            mapped["upper_rotation"] + 30 + 90,
            mapped["upper_world_rotation"], places=7,
        )
        self.assertAlmostEqual(
            mapped["lower_rotation"] + mapped["upper_world_rotation"] - 90,
            mapped["lower_world_rotation"], places=7,
        )

    def test_solve_chain_returns_clamped_geometry_and_rotation_mapping(self):
        result, mapped = solve_rig_ik_chain(
            (0, 0), (200, 0), 60, 40, parent_world_rotation=15,
        )
        self.assertFalse(result.reachable)
        self.assertAlmostEqual(math.dist(result.root, result.target), 100)
        self.assertTrue(math.isfinite(mapped["upper_rotation"]))
        self.assertTrue(math.isfinite(mapped["lower_rotation"]))

    def test_duplicate_chain_ids_rejected(self):
        base = {
            "id": "arm", "root_part": "shoulder", "upper_part": "upper_arm",
            "lower_part": "forearm", "upper_length": 40, "lower_length": 32,
            "target": {"space": "world", "x": 10, "y": 20},
        }
        with self.assertRaises(RigIKError):
            validate_ik_chains(self.rig, [base, dict(base)])


    def test_rejects_non_hierarchical_chain(self):
        chain = {
            "id": "arm", "root_part": "shoulder", "upper_part": "forearm",
            "lower_part": "upper_arm", "upper_length": 40, "lower_length": 32,
            "target": {"space": "world", "x": 10, "y": 20},
        }
        with self.assertRaises(RigIKError):
            validate_ik_chains(self.rig, [chain])

    def test_rejects_non_finite_target_coordinates(self):
        chain = {
            "id": "arm", "root_part": "shoulder", "upper_part": "upper_arm",
            "lower_part": "forearm", "upper_length": 40, "lower_length": 32,
            "target": {"space": "world", "x": float("nan"), "y": 20},
        }
        with self.assertRaises(RigIKError):
            validate_ik_chains(self.rig, [chain])


if __name__ == "__main__":
    unittest.main()
