import unittest

from services.reel_rig_animation import (
    ReelRigAnimationError,
    apply_rig_animation_spec,
    build_rig_animation_spec,
)


class ReelRigAnimationTests(unittest.TestCase):
    def _payload(self):
        return {
            "fps": 30,
            "frame_count": 2,
            "targets": [
                {
                    "frame_index": 1, "center_x": 0.5, "center_y": 0.5,
                    "scale": 1.0, "rotation_degrees": 0,
                    "confidence": 0.9, "visible": True,
                    "landmarks": {
                        "left_wrist": [0.35, 0.45, 0.9],
                        "right_wrist": [0.65, 0.45, 0.9],
                        "left_ankle": [0.44, 0.9, 0.9],
                        "right_ankle": [0.56, 0.9, 0.9],
                    },
                },
                {
                    "frame_index": 2, "center_x": 0.52, "center_y": 0.5,
                    "scale": 1.1, "rotation_degrees": 2,
                    "confidence": 0.9, "visible": True,
                    "landmarks": {
                        "left_wrist": [0.36, 0.43, 0.9],
                        "right_wrist": [0.67, 0.44, 0.9],
                        "left_ankle": [0.45, 0.91, 0.9],
                        "right_ankle": [0.58, 0.91, 0.9],
                    },
                },
            ],
        }

    def test_emits_root_and_four_limb_ik_keyframes(self):
        spec = build_rig_animation_spec(
            self._payload(), width=1080, height=1920, rig_reference_height=1200
        )
        self.assertEqual(len(spec["sprite_motion"]["keyframes"]), 2)
        self.assertEqual(
            set(spec["required_ik_chains"]),
            {"left_arm", "right_arm", "left_leg", "right_leg"},
        )
        self.assertEqual(len(spec["ik_target_keyframes"]["left_arm"]), 2)

    def test_missing_pose_does_not_fall_back_to_static_character(self):
        payload = self._payload()
        for target in payload["targets"]:
            target["visible"] = False
        with self.assertRaises(ReelRigAnimationError):
            build_rig_animation_spec(
                payload, width=1080, height=1920, rig_reference_height=1200
            )

    def test_rejects_frame_count_mismatch(self):
        payload = self._payload()
        payload["frame_count"] = 3
        with self.assertRaises(ReelRigAnimationError):
            build_rig_animation_spec(
                payload, width=1080, height=1920, rig_reference_height=1200
            )

    def test_applies_pose_keyframes_to_engine_character_and_sprite(self):
        spec = build_rig_animation_spec(
            self._payload(), width=1080, height=1920, rig_reference_height=1200
        )
        character = {"ik_chains": [
            {"id": name, "target": {"space": "root_local", "x": 0, "y": 0}}
            for name in ("left_arm", "right_arm", "left_leg", "right_leg")
        ]}
        sprite = {"character_id": "patya"}
        animated_character, animated_sprite = apply_rig_animation_spec(
            character, sprite, spec
        )
        self.assertEqual(len(animated_sprite["keyframes"]), 2)
        self.assertEqual(
            len(next(c for c in animated_character["ik_chains"] if c["id"] == "left_arm")["target"]["keyframes"]),
            2,
        )
        self.assertNotIn("keyframes", sprite)

    def test_rejects_missing_engine_ik_chain(self):
        spec = build_rig_animation_spec(
            self._payload(), width=1080, height=1920, rig_reference_height=1200
        )
        with self.assertRaises(ReelRigAnimationError):
            apply_rig_animation_spec({"ik_chains": []}, {}, spec)

    def test_low_visibility_joint_is_omitted(self):
        payload = self._payload()
        payload["targets"][0]["landmarks"]["left_wrist"][2] = 0.1
        spec = build_rig_animation_spec(
            payload, width=1080, height=1920, rig_reference_height=1200
        )
        self.assertEqual(len(spec["ik_target_keyframes"]["left_arm"]), 1)


if __name__ == "__main__":
    unittest.main()
