import json
import tempfile
import unittest
from pathlib import Path

from untraced_2d_engine.script_to_pipeline import (
    ScriptPipelineError,
    _scale_keyframe_times,
    _write_srt,
    build_universal_script_plan,
    parse_script,
)


SAMPLE = """PRATU & RUTUJA – COLLEGE TO CAFETERIA

Scene 1 – Morning Ride (0–8 sec)
Visual: सकाळची वेळ. Pratu bike चालवत आहे.
Rutuja: “Pratu, आज कॉलेजला उशीर होणार नाही ना?”
Pratu: “तू सोबत असताना उशीर कसा होईल?”

Scene 2 – College Entrance (8–16 sec)
Visual: कॉलेजचा entrance दिसतो.
Rutuja: “Finally! पोहोचलो आपण.”
Pratu: “हो, पण आधी एक काम आहे.”

Scene 3 – Bike Parking (16–24 sec)
Visual: Pratu bike parking मध्ये थांबवतो.
Rutuja: “आता सांग, काय काम आहे?”
Pratu: “आधी cafeteria मध्ये coffee!”

Scene 4 – Walking to Cafeteria (24–32 sec)
Visual: दोघे corridor मधून चालत जातात.
Rutuja: “तुला फक्त coffee आठवते!”
Pratu: “मला तुझ्यासोबत coffee प्यायला आवडतं.”

Scene 5 – Cafeteria Moment (32–40 sec)
Visual: दोघे cafeteria मध्ये coffee घेतात.
Rutuja: “आजचा दिवस छान जाणार असं वाटतंय.”
Pratu: “कारण सुरुवात तुझ्यासोबत झालीये.”

Scene 6 – Ending Shot (40–48 sec)
Visual: खिडकीतून sunlight येत आहे.
Rutuja: “चल, आता lecture ला जाऊया!”
Pratu: “हो मॅडम!”

Ending Text:
Some college days become beautiful memories.
UNTRACED
"""


class ScriptToPipelineTests(unittest.TestCase):
    def test_parses_six_scenes_dialogues_and_visual_prompts(self):
        scenes = parse_script(SAMPLE)
        self.assertEqual(len(scenes), 6)
        self.assertEqual(scenes[0]["scene_number"], 1)
        self.assertEqual(scenes[0]["duration_sec"], 8.0)
        self.assertEqual(scenes[0]["dialogues"][0]["speaker"], "Rutuja")
        self.assertIn("सकाळची वेळ", scenes[0]["visual"])
        self.assertIn("2D anime cinematic artwork", scenes[0]["visual_prompt"])
        self.assertEqual(scenes[-1]["ending"]["quote"], "Some college days become beautiful memories.")
        self.assertEqual(scenes[-1]["ending"]["brand"], "UNTRACED")

    def test_accepts_flexible_scene_headers_and_generic_marathi_speakers(self):
        raw = """Scene 1: Opening
Action: शहरातील सकाळचा रस्ता.
निवेदक: आजची गोष्ट सुरू होते.

Scene 2 / 8-14s
Scene: कॉलेजच्या गेटजवळ दोघे भेटतात.
Meera: तयार आहेस ना?
Character B: हो, चला!
"""
        scenes = parse_script(raw)
        self.assertEqual([scene["scene_number"] for scene in scenes], [1, 2])
        self.assertEqual((scenes[0]["start_sec"], scenes[0]["end_sec"]), (0.0, 8.0))
        self.assertEqual((scenes[1]["start_sec"], scenes[1]["end_sec"]), (8.0, 14.0))
        self.assertEqual(scenes[0]["dialogues"][0]["speaker"], "निवेदक")
        self.assertIn("शहरातील सकाळचा रस्ता", scenes[0]["visual"])
        self.assertEqual(scenes[1]["dialogues"][1]["speaker"], "Character B")

    def test_srt_uses_real_newlines_not_literal_backslash_sequences(self):
        scene = parse_script(SAMPLE)[0]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "captions.srt"
            _write_srt([scene], [8.0], path)
            content = path.read_text(encoding="utf-8")
            self.assertIn("\\n", content)
            self.assertNotIn("\\\\n", content)
            self.assertTrue(content.startswith("1\\n00:00:00,000 -->"))

    def test_universal_plan_exports_any_scene_count_without_claiming_video_render(self):
        raw = """Scene 1: Opening
Action: शहरातील सकाळचा रस्ता.
निवेदक: आजची गोष्ट सुरू होते.

Scene 2 / 6-12s
Visual: कॉलेजच्या गेटजवळ दोघे भेटतात.
Meera: तयार आहेस ना?
Character B: हो, चला!
"""
        with tempfile.TemporaryDirectory() as temp:
            result = build_universal_script_plan(raw, temp)
            plan = json.loads(Path(result["scene_plan"]).read_text(encoding="utf-8"))
            prompts = Path(result["prompts"]).read_text(encoding="utf-8")
            subtitles = Path(result["subtitles"]).read_text(encoding="utf-8")
            self.assertEqual(plan["scene_count"], 2)
            self.assertEqual(len(plan["scenes"]), 2)
            self.assertIn("Meera", plan["characters"])
            self.assertIn("Character B", prompts)
            self.assertIn("आजची गोष्ट सुरू होते", subtitles)
            self.assertNotIn("Every story leaves a mark", subtitles)
            self.assertTrue(subtitles.startswith("1\\n00:00:00,000 -->"))

    def test_rejects_overlapping_and_invalid_scene_ranges(self):
        overlap = """Scene 1 – First (0–8 sec)
Visual: road
Scene 2 – Second (7–10 sec)
Visual: gate"""
        with self.assertRaisesRegex(ScriptPipelineError, "must not overlap"):
            parse_script(overlap)
        invalid = """Scene 1 – First (8–8 sec)
Visual: road"""
        with self.assertRaisesRegex(ScriptPipelineError, "end time"):
            parse_script(invalid)

    def test_subtitle_sidecar_uses_cumulative_scene_and_dialogue_timing(self):
        scenes = parse_script(SAMPLE)[:2]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "subtitles.srt"
            _write_srt(scenes, [8.0, 10.0], path)
            content = path.read_text(encoding="utf-8")
            self.assertIn("00:00:00,000 --> 00:00:", content)
            self.assertIn("00:00:08,", content)
            self.assertIn("Rutuja:", content)
            self.assertIn("Pratu:", content)

    def test_final_four_seconds_reserve_space_for_ending_quote_and_wordmark(self):
        final_scene = parse_script(SAMPLE)[-1]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "subtitles.srt"
            _write_srt([final_scene], [8.0], path)
            content = path.read_text(encoding="utf-8")
            self.assertIn("00:00:04,000 --> 00:00:08,000", content)
            self.assertIn("Some college days become beautiful memories.", content)
            self.assertIn("UNTRACED", content)

    def test_keyframe_scaling_preserves_scene_structure(self):
        project = {"duration": 8, "camera": {"keyframes": [
            {"time": 0, "zoom": 1}, {"time": 8, "zoom": 1.1}],
            "sprites": [{"keyframes": [{"time": 4, "x": 10}]}]}}
        _scale_keyframe_times(project, 1.5)
        self.assertEqual(project["camera"]["keyframes"][1]["time"], 12)
        self.assertEqual(project["camera"]["sprites"][0]["keyframes"][0]["time"], 6)
        self.assertEqual(project["duration"], 8)


if __name__ == "__main__":
    unittest.main()
