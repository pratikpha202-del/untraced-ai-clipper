"""Tests for the six-preset mood-aware anime style director."""
import unittest

from services.anime_style_director import (
    STYLE_PRESETS, build_scene_prompts, choose_style, compile_script_scenes,
)


class AnimeStyleDirectorTests(unittest.TestCase):
    def test_all_six_presets_exist(self):
        self.assertEqual(len(STYLE_PRESETS), 6)

    def test_mood_selection(self):
        self.assertEqual(choose_style({"emotion": "romantic love"}), "modern_cinematic")
        self.assertEqual(choose_style({"action": "fight and chase"}), "bold_action")
        self.assertEqual(choose_style({"setting": "rainy night with neon"}), "lofi")
        self.assertEqual(choose_style({"action": "childhood memory flashback"}), "retro_90s")
        self.assertEqual(choose_style({"setting": "quiet forest and leaves"}), "painterly")
        self.assertEqual(choose_style({"action": "pencil manga sketch"}), "manga_sketch")

    def test_explicit_style_overrides_scene_mood(self):
        self.assertEqual(choose_style({"action": "fight"}, "painterly"), "painterly")

    def test_locked_style_is_preserved_and_prompts_have_both_channels(self):
        result = build_scene_prompts(
            {"action": "walks slowly", "emotion": "sad", "setting": "bus stop"},
            "young Indian man, blue hoodie", locked_style="retro_90s",
        )
        self.assertEqual(result["style"], "retro_90s")
        self.assertIn("blue hoodie", result["image_prompt"])
        self.assertIn("actual character body parts", result["motion_prompt"])

    def test_script_compiler_locks_one_style_and_reuses_character_bible(self):
        result = compile_script_scenes(
            [
                {"scene": 1, "action": "two lovers meet", "emotion": "romantic", "characters": ["a"]},
                {"scene": 2, "action": "they walk in rain", "emotion": "sad", "characters": ["a"]},
            ],
            {"characters": [{"id": "a", "name": "A", "face_and_hair": "long black hair",
                             "body_and_posture": "slim build", "fixed_costume": "white shirt"}]},
            project_style="auto",
        )
        self.assertTrue(result["style_locked"])
        self.assertEqual(result["scenes"][0]["style"], result["scenes"][1]["style"])
        self.assertIn("long black hair", result["scenes"][1]["image_prompt"])


if __name__ == "__main__":
    unittest.main()
