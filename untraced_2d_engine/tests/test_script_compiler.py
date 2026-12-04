import unittest

from untraced_2d_engine.script_compiler import ScriptCompileError, compile_script_plan


class ScriptCompilerTests(unittest.TestCase):
    def test_compiles_multiple_narration_beats_to_renderer_scenes(self):
        plan = {
            "title": "A short story",
            "fps": 24,
            "words_per_minute": 120,
            "characters": {"hero": {"identity_lock": True}},
            "scenes": [
                {"id": "opening", "narration": "One two three four", "visual": {
                    "background": "assets/bg.png", "sprites": [{"asset": "assets/hero.png"}]}},
                {"id": "turn", "narration": "A longer emotional beat unfolds here.",
                 "duration": 3.5, "shot_type": "close-up", "story_beat": "reveal",
                 "visual": {"background_layers": [{"asset": "assets/bg.png"}], "sprites": []}},
            ],
            "transition": {"type": "crossfade", "duration": 0.25},
        }
        result = compile_script_plan(plan)
        self.assertEqual(len(result["scenes"]), 2)
        self.assertEqual(result["scenes"][0]["duration"], 2.0)
        self.assertEqual(result["scenes"][1]["duration"], 3.5)
        self.assertEqual(result["scenes"][1]["narration"], "A longer emotional beat unfolds here.")
        self.assertEqual(result["scenes"][1]["shot_type"], "close-up")
        self.assertEqual(result["script_metadata"]["scene_count"], 2)
        self.assertEqual(result["transition"]["type"], "crossfade")

    def test_rejects_duplicate_scene_ids(self):
        plan = {"title": "bad", "scenes": [
            {"id": "same", "visual": {"background": "a.png"}},
            {"id": "same", "visual": {"background": "b.png"}},
        ]}
        with self.assertRaises(ScriptCompileError):
            compile_script_plan(plan)

    def test_rejects_scene_without_visual_asset(self):
        with self.assertRaisesRegex(ScriptCompileError, "requires a background"):
            compile_script_plan({"title": "bad", "scenes": [{"visual": {"sprites": []}}]})

    def test_duration_estimated_from_narration_when_missing(self):
        result = compile_script_plan({"title": "timing", "words_per_minute": 120,
            "scenes": [{"narration": "one two three four", "visual": {"background": "bg.png"}}]})
        self.assertEqual(result["scenes"][0]["duration"], 2.0)


if __name__ == "__main__":
    unittest.main()
