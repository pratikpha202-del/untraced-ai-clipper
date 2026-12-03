import unittest

from untraced_2d_engine.engine import (
    EngineError,
    _apply_lipsync_to_scenes,
    _resolve_aspect,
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

    def test_lipsync_requires_one_offset_per_scene(self):
        with self.assertRaisesRegex(EngineError, "one lip-sync offset"):
            _apply_lipsync_to_scenes([{"sprites": []}], [], "mouth", [])


if __name__ == "__main__":
    unittest.main()
