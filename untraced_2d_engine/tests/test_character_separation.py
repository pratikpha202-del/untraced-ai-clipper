import unittest

from untraced_2d_engine.character_separation import (
    CharacterSeparationError, compile_character_scene, normalize_character_registry,
)


class CharacterSeparationTests(unittest.TestCase):
    def setUp(self):
        self.registry = normalize_character_registry([
            {"char_id": "CHAR_01", "label": "Main Male",
             "visual_signature": "short messy black hair, forest-green overshirt",
             "default_position": "left foreground"},
            {"char_id": "CHAR_02", "label": "Main Female",
             "visual_signature": "long wavy brown hair, dusty mauve top",
             "default_position": "right foreground"},
        ])

    def test_scene_compiles_separate_identity_and_positions(self):
        scene = compile_character_scene({
            "active_characters": ["CHAR_01", "CHAR_02"],
            "action_and_framing": "Both sit across a cafe table, medium two-shot.",
        }, self.registry)
        lock = scene["character_lock"]
        self.assertEqual(lock["spatial_assignments"], {
            "left foreground": "CHAR_01", "right foreground": "CHAR_02"})
        self.assertEqual([c["char_id"] for c in lock["active_characters"]],
                         ["CHAR_01", "CHAR_02"])
        self.assertIn("never swap, blend, duplicate or merge faces", scene["engine_prompt"])
        self.assertIn("forest-green overshirt", scene["engine_prompt"])
        self.assertIn("dusty mauve top", scene["engine_prompt"])

    def test_rejects_duplicate_ids_and_missing_signatures(self):
        with self.assertRaisesRegex(CharacterSeparationError, "duplicate character id"):
            normalize_character_registry([
                {"char_id": "A", "visual_signature": "x", "default_position": "left"},
                {"char_id": "A", "visual_signature": "y", "default_position": "right"},
            ])
        with self.assertRaisesRegex(CharacterSeparationError, "visual_signature"):
            normalize_character_registry([
                {"char_id": "A", "default_position": "left"},
            ])

    def test_rejects_unknown_or_duplicate_active_characters(self):
        with self.assertRaisesRegex(CharacterSeparationError, "unknown active"):
            compile_character_scene({"active_characters": ["CHAR_03"]}, self.registry)
        with self.assertRaisesRegex(CharacterSeparationError, "duplicate IDs"):
            compile_character_scene({"active_characters": ["CHAR_01", "CHAR_01"]}, self.registry)

    def test_rejects_two_characters_assigned_to_same_frame_position(self):
        registry = normalize_character_registry([
            {"char_id": "A", "visual_signature": "red jacket", "default_position": "center"},
            {"char_id": "B", "visual_signature": "blue jacket", "default_position": "center"},
        ])
        with self.assertRaisesRegex(CharacterSeparationError, "spatial collision"):
            compile_character_scene({"active_characters": ["A", "B"]}, registry)

    def test_does_not_mutate_master_registry_or_scene(self):
        original_scene = {"active_characters": ["CHAR_01"]}
        original_profile = self.registry["CHAR_01"]["visual_signature"]
        result = compile_character_scene(original_scene, self.registry)
        result["character_lock"]["active_characters"][0]["visual_signature"] = "changed"
        self.assertEqual(original_scene, {"active_characters": ["CHAR_01"]})
        self.assertEqual(self.registry["CHAR_01"]["visual_signature"], original_profile)


if __name__ == "__main__":
    unittest.main()
