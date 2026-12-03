import unittest

from untraced_2d_engine.engine import (
    EngineError,
    _apply_lipsync_to_scenes,
    _resolve_aspect,
    _resolve_rig_transforms,
    _scene_transition_overlaps,
)


class EngineRenderContractTests(unittest.TestCase):
    def test_project_aspect_is_used_when_no_override_is_given(self):
        self.assertEqual(_resolve_aspect({"aspect_ratio": "16:9"}, None), "16:9")

    def test_explicit_aspect_override_wins_over_project(self):
        self.assertEqual(_resolve_aspect({"aspect_ratio": "16:9"}, "9:16"), "9:16")

    def test_missing_project_aspect_defaults_to_vertical(self):
        self.assertEqual(_resolve_aspect({}, None), "9:16")

    def test_invalid_aspect_is_rejected(self):
        with self.assertRaisesRegex(EngineError, "aspect must be"):
            _resolve_aspect({"aspect_ratio": "1:1"}, None)

    def test_lipsync_targets_only_matching_character(self):
        scenes = [{
            "sprites": [
                {"character_id": "hero", "part_states": {}},
                {"character_id": "friend", "part_states": {"mouth": [{"time": 0, "state": "closed"}]}},
            ]
        }]
        timeline = [{"time": 0.0, "state": "open"}, {"time": 1.0, "state": "closed"}]
        _apply_lipsync_to_scenes(scenes, timeline, "mouth", [0.0], character_id="hero")
        self.assertEqual(scenes[0]["sprites"][0]["part_states"]["mouth"], timeline)
        self.assertEqual(
            scenes[0]["sprites"][1]["part_states"]["mouth"],
            [{"time": 0, "state": "closed"}],
        )

    def test_lipsync_without_character_id_preserves_legacy_all_sprite_behavior(self):
        scenes = [{"sprites": [{"character_id": "hero"}, {"character_id": "friend"}]}]
        timeline = [{"time": 0.0, "state": "open"}]
        _apply_lipsync_to_scenes(scenes, timeline, "mouth", [0.0])
        self.assertEqual(scenes[0]["sprites"][0]["part_states"]["mouth"], timeline)
        self.assertEqual(scenes[0]["sprites"][1]["part_states"]["mouth"], timeline)


    def test_parent_child_rig_transforms_inherit_rotation_and_scale(self):
        rig = [
            {"id": "torso", "asset": "torso.png", "x": 10, "y": 0},
            {"id": "head", "asset": "head.png", "parent": "torso", "x": 5, "y": 0},
        ]
        root = {"x": 100, "y": 100, "scale": 2, "rotation": 90, "opacity": 1}
        result = _resolve_rig_transforms(rig, {}, 0, root)
        self.assertAlmostEqual(result["torso"]["x"], 100)
        self.assertAlmostEqual(result["torso"]["y"], 120)
        self.assertAlmostEqual(result["head"]["x"], 100)
        self.assertAlmostEqual(result["head"]["y"], 130)
        self.assertEqual(result["head"]["scale"], 2)
        self.assertEqual(result["head"]["rotation"], 90)

    def test_parent_child_rig_rejects_missing_parent(self):
        rig = [{"id": "head", "asset": "head.png", "parent": "missing"}]
        root = {"x": 0, "y": 0, "scale": 1, "rotation": 0, "opacity": 1}
        with self.assertRaisesRegex(EngineError, "unknown parent"):
            _resolve_rig_transforms(rig, {}, 0, root)

    def test_parent_child_rig_rejects_cycles(self):
        rig = [
            {"id": "head", "asset": "head.png", "parent": "body"},
            {"id": "body", "asset": "body.png", "parent": "head"},
        ]
        root = {"x": 0, "y": 0, "scale": 1, "rotation": 0, "opacity": 1}
        with self.assertRaisesRegex(EngineError, "parent cycle"):
            _resolve_rig_transforms(rig, {}, 0, root)

    def test_scene_transitions_honor_each_incoming_scene(self):
        scenes = [
            {"id": "one"},
            {"id": "two", "transition_in": "cut"},
            {"id": "three", "transition_in": {"type": "crossfade", "duration": 0.25}},
        ]
        frames = [[None] * 10, [None] * 10, [None] * 10]
        self.assertEqual(_scene_transition_overlaps(scenes, frames, "crossfade", 0.18, 24), [0, 6])

    def test_match_action_transition_uses_global_crossfade_fallback(self):
        scenes = [{"id": "one"}, {"id": "two", "transition_in": "match_action"}]
        frames = [[None] * 10, [None] * 10]
        self.assertEqual(_scene_transition_overlaps(scenes, frames, "crossfade", 0.18, 24), [4])


    def test_scene_timing_applies_lipsync_before_render_with_crossfade_offsets(self):
        from untraced_2d_engine.engine import _prepare_scene_timing

        scenes = [
            {"duration": 1.0, "sprites": [{"character_id": "hero"}]},
            {"duration": 1.0, "transition_in": {"type": "crossfade", "duration": 0.25},
             "sprites": [{"character_id": "hero"}]},
        ]
        timeline = [
            {"time": 0.0, "state": "closed"},
            {"time": 0.8, "state": "open"},
            {"time": 1.2, "state": "closed"},
        ]
        counts, overlaps = _prepare_scene_timing(
            scenes, "cut", 0.0, 24, timeline, "mouth", "hero",
        )
        self.assertEqual(counts, [24, 24])
        self.assertEqual(overlaps, [6])
        # Scene 2 begins at 0.75s on the final output timeline; its active
        # mouth state at that instant must be present at local t=0.
        self.assertEqual(
            scenes[1]["sprites"][0]["part_states"]["mouth"][0],
            {"time": 0.0, "state": "closed"},
        )
        second_state = scenes[1]["sprites"][0]["part_states"]["mouth"][1]
        self.assertAlmostEqual(second_state["time"], 0.05)
        self.assertEqual(second_state["state"], "open")

    def test_lipsync_requires_one_offset_per_scene(self):
        with self.assertRaisesRegex(EngineError, "one lip-sync offset"):
            _apply_lipsync_to_scenes([{"sprites": []}], [], "mouth", [])


if __name__ == "__main__":
    unittest.main()
