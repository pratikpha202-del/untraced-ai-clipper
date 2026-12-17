import unittest
from untraced_2d_engine.video_analysis.retarget import PoseRetargetError, retarget_pose_sequence

def pose(offset=0.0):
    return {
        "left_shoulder": {"x": 0.40 + offset, "y": 0.30},
        "right_shoulder": {"x": 0.60 + offset, "y": 0.30},
        "left_hip": {"x": 0.44 + offset, "y": 0.58},
        "right_hip": {"x": 0.56 + offset, "y": 0.58},
        "left_elbow": {"x": 0.32 + offset, "y": 0.43},
        "right_elbow": {"x": 0.68 + offset, "y": 0.43},
        "left_wrist": {"x": 0.28 + offset, "y": 0.55},
        "right_wrist": {"x": 0.72 + offset, "y": 0.55},
        "left_knee": {"x": 0.44 + offset, "y": 0.78},
        "right_knee": {"x": 0.56 + offset, "y": 0.78},
        "left_ankle": {"x": 0.42 + offset, "y": 0.96},
        "right_ankle": {"x": 0.58 + offset, "y": 0.96},
    }

class PoseRetargetTests(unittest.TestCase):
    def test_builds_renderer_shaped_keyframes(self):
        result = retarget_pose_sequence([
            {"time": 0.0, "landmarks": pose()},
            {"time": 0.5, "landmarks": pose(0.05)},
        ])
        sprite = result["sprite"]
        self.assertEqual(sprite["keyframes"][0]["x"], 540.0)
        self.assertEqual(sprite["keyframes"][1]["x"], 594.0)
        self.assertEqual(sprite["keyframes"][0]["y"], 844.8)
        self.assertEqual(set(sprite["part_motion"]), {
            "left_upper_arm", "left_lower_arm", "right_upper_arm", "right_lower_arm",
            "left_upper_leg", "left_lower_leg", "right_upper_leg", "right_lower_leg",
        })
        self.assertEqual(len(sprite["part_motion"]["left_upper_arm"]["keyframes"]), 2)
        self.assertEqual(result["source_pose"]["frame_count"], 2)

    def test_rejects_low_confidence(self):
        weak = pose()
        weak["left_wrist"]["visibility"] = 0.1
        with self.assertRaisesRegex(PoseRetargetError, "confidence"):
            retarget_pose_sequence([
                {"time": 0, "landmarks": weak}, {"time": 1, "landmarks": pose()}
            ])

    def test_rejects_non_monotonic_timestamps(self):
        with self.assertRaisesRegex(PoseRetargetError, "strictly increasing"):
            retarget_pose_sequence([
                {"time": 1, "landmarks": pose()}, {"time": 1, "landmarks": pose()}
            ])

    def test_rejects_missing_landmark(self):
        missing = pose()
        del missing["right_ankle"]
        with self.assertRaisesRegex(PoseRetargetError, "missing pose landmark"):
            retarget_pose_sequence([
                {"time": 0, "landmarks": missing}, {"time": 1, "landmarks": pose()}
            ])

    def test_supports_custom_rig_part_map(self):
        result = retarget_pose_sequence([
            {"time": 0, "landmarks": pose()}, {"time": 1, "landmarks": pose(0.01)}
        ], part_map={"arm_L": ("left_shoulder", "left_elbow")})
        self.assertIn("arm_L", result["sprite"]["part_motion"])


    def test_binds_source_pose_to_complete_authored_rig(self):
        from untraced_2d_engine.video_analysis.retarget import retarget_pose_to_character_rig
        ids = [
            "head", "torso", "left_upper_arm", "left_lower_arm", "left_hand",
            "right_upper_arm", "right_lower_arm", "right_hand",
            "left_upper_leg", "left_lower_leg", "left_foot",
            "right_upper_leg", "right_lower_leg", "right_foot", "eyes", "mouth",
        ]
        parents = {"head":"torso","eyes":"head","mouth":"head","left_upper_arm":"torso","left_lower_arm":"left_upper_arm","left_hand":"left_lower_arm","right_upper_arm":"torso","right_lower_arm":"right_upper_arm","right_hand":"right_lower_arm","left_upper_leg":"torso","left_lower_leg":"left_upper_leg","left_foot":"left_lower_leg","right_upper_leg":"torso","right_lower_leg":"right_upper_leg","right_foot":"right_lower_leg"}
        character = {
            "character_id": "hero_v1", "identity_lock": True,
            "rig": [
                {"id": part_id, "asset": part_id + ".png",
                 **({"parent": parents[part_id]} if part_id in parents else {}),
                 **({"pivot": [4, 4]} if part_id in {
                     "left_upper_arm", "left_lower_arm", "right_upper_arm",
                     "right_lower_arm", "left_upper_leg", "left_lower_leg",
                     "right_upper_leg", "right_lower_leg"
                 } else {})}
                for part_id in ids
            ],
        }
        result = retarget_pose_to_character_rig([
            {"time": 0, "landmarks": pose()},
            {"time": 0.5, "landmarks": pose(0.02)},
        ], character)
        self.assertEqual(result["character_id"], "hero_v1")
        self.assertEqual(len(result["rig_binding"]["limb_pivots_validated"]), 8)
        self.assertEqual(result["sprite"]["keyframes"][0]["scale"], 1.0)
        self.assertEqual(set(result["sprite"]["part_motion"]), {
            "left_upper_arm", "left_lower_arm", "right_upper_arm", "right_lower_arm",
            "left_upper_leg", "left_lower_leg", "right_upper_leg", "right_lower_leg",
        })
        self.assertEqual(result["sprite"]["easing"], "linear")

    def test_rig_binding_rejects_missing_limb_pivot(self):
        from untraced_2d_engine.video_analysis.retarget import retarget_pose_to_character_rig
        ids = [
            "head", "torso", "left_upper_arm", "left_lower_arm", "left_hand",
            "right_upper_arm", "right_lower_arm", "right_hand",
            "left_upper_leg", "left_lower_leg", "left_foot",
            "right_upper_leg", "right_lower_leg", "right_foot", "eyes", "mouth",
        ]
        parents = {"head":"torso","eyes":"head","mouth":"head","left_upper_arm":"torso","left_lower_arm":"left_upper_arm","left_hand":"left_lower_arm","right_upper_arm":"torso","right_lower_arm":"right_upper_arm","right_hand":"right_lower_arm","left_upper_leg":"torso","left_lower_leg":"left_upper_leg","left_foot":"left_lower_leg","right_upper_leg":"torso","right_lower_leg":"right_upper_leg","right_foot":"right_lower_leg"}
        character = {"character_id": "hero", "identity_lock": True,
                     "rig": [{"id": part_id, "asset": part_id + ".png",
                              **({"parent": parents[part_id]} if part_id in parents else {}),
                              **({"pivot": [2, 2]} if part_id != "left_upper_arm" and part_id.endswith(("arm", "leg")) else {})}
                             for part_id in ids]}
        with self.assertRaisesRegex(PoseRetargetError, "requires an authored"):
            retarget_pose_to_character_rig([
                {"time": 0, "landmarks": pose()},
                {"time": 1, "landmarks": pose(0.01)},
            ], character)

if __name__ == "__main__":
    unittest.main()
