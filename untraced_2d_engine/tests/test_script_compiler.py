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

    def test_dialogue_speaker_subtitle_acting_and_wardrobe_are_preserved(self):
        result = compile_script_plan({
            "title": "Cafe conversation",
            "scenes": [{
                "id": "cafe-talk", "narration": "They sit down.",
                "speaker": "Meera", "dialogue": "Can we talk for a minute?",
                "acting": {"mood": "concerned", "action": "sit and look down"},
                "wardrobe": {"character_id": "meera", "variant": "approved-cafe-outfit"},
                "visual": {"background": "assets/cafe.png", "sprites": []},
            }],
        })
        scene = result["scenes"][0]
        self.assertEqual(scene["speaker"], "Meera")
        self.assertEqual(scene["dialogue"], "Can we talk for a minute?")
        self.assertTrue(scene["subtitle"])
        self.assertEqual(scene["acting"]["mood"], "concerned")
        self.assertEqual(scene["wardrobe"]["variant"], "approved-cafe-outfit")
        self.assertEqual(result["script_metadata"]["compiler"], "untraced-script-plan-v4-adaptive-timing")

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

    def test_target_runtime_is_adaptively_allocated_without_changing_narration(self):
        result = compile_script_plan({
            "title": "Adaptive runtime", "words_per_minute": 120, "target_duration_seconds": 20,
            "scenes": [
                {"id": "short", "narration": "One two.", "visual": {"background": "a.png"}},
                {"id": "long", "narration": "This is a much longer narration beat with more words.", "visual": {"background": "b.png"}},
            ],
        })
        durations = [scene["duration"] for scene in result["scenes"]]
        self.assertAlmostEqual(sum(durations), 20.0)
        self.assertGreater(durations[1], durations[0])
        self.assertEqual(result["scenes"][0]["narration"], "One two.")
        self.assertTrue(result["script_metadata"]["adaptive_timing"])

    def test_explicit_scene_duration_is_preserved_in_target_runtime(self):
        result = compile_script_plan({
            "title": "Mixed timing", "target_duration_seconds": 12,
            "scenes": [
                {"id": "fixed", "narration": "Fixed beat.", "duration": 4, "visual": {"background": "a.png"}},
                {"id": "auto", "narration": "Automatic beat with several words.", "visual": {"background": "b.png"}},
            ],
        })
        self.assertEqual(result["scenes"][0]["duration"], 4)
        self.assertAlmostEqual(sum(scene["duration"] for scene in result["scenes"]), 12)

    def test_target_runtime_rejects_impossible_duration(self):
        with self.assertRaisesRegex(ScriptCompileError, "outside the capacity"):
            compile_script_plan({"title": "Too short", "target_duration_seconds": 1,
                "scenes": [{"narration": "Beat", "visual": {"background": "a.png"}}]})

if __name__ == "__main__":
    unittest.main()
