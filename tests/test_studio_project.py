import tempfile
import unittest
from pathlib import Path

from services.studio_project import create_project, slugify, build_script_scene_plan, split_script_into_beats
from services.gemini_tts import split_text


class StudioProjectTests(unittest.TestCase):
    def test_slugify(self):
        self.assertEqual(slugify("My First Video!"), "my-first-video")

    def test_create_project_and_flow_prompts(self):
        with tempfile.TemporaryDirectory() as temp:
            result = create_project("Ocean mysteries", root=temp, scene_count=3)
            folder = Path(result["folder"])
            self.assertTrue((folder / "project.json").is_file())
            self.assertTrue((folder / "FLOW_IMPORT_GUIDE.md").is_file())
            self.assertEqual(len(result["scenes"]), 3)
            self.assertEqual(result["scenes"][0]["filename"], "scene_001.png")

    def test_new_project_waits_for_script_instead_of_creating_70_generic_scenes(self):
        with tempfile.TemporaryDirectory() as temp:
            result = create_project("Ocean mysteries", root=temp)
            self.assertEqual(result["scenes"], [])
            self.assertEqual(result["scene_count"], 0)
            self.assertEqual(result["status"], "script_pending")

    def test_scene_plan_is_derived_from_script_and_preserves_narration_beats(self):
        with tempfile.TemporaryDirectory() as temp:
            project = create_project("Ocean mysteries", root=temp)
            script = "The ocean is vast and dark. Strange lights appear beneath the waves. Scientists investigate the mystery."
            manifest = build_script_scene_plan(project["folder"], "Ocean mysteries", script, target_words_per_scene=8)
            self.assertGreater(len(manifest["scenes"]), 1)
            self.assertEqual(manifest["scene_count"], len(manifest["scenes"]))
            self.assertTrue(all(scene["narration_beat"] for scene in manifest["scenes"]))
            self.assertTrue(all("Depict this exact narration moment" in scene["prompt"] for scene in manifest["scenes"]))
            self.assertEqual(" ".join(scene["narration_beat"] for scene in manifest["scenes"]), script)

    def test_split_script_into_beats_keeps_exact_text(self):
        script = "First sentence. Second sentence is longer than the limit. Third one."
        beats = split_script_into_beats(script, target_words_per_scene=4)
        self.assertEqual(" ".join(beats), script)

    def test_empty_topic_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(ValueError):
                create_project("  ", root=temp)

    def test_split_text_preserves_content(self):
        text = "First sentence. Second sentence.\n\nThird paragraph."
        chunks = split_text(text, max_chars=200)
        self.assertEqual(" ".join(chunks), "First sentence. Second sentence. Third paragraph.")

    def test_split_long_text(self):
        text = "word " * 900
        chunks = split_text(text, max_chars=500)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(chunk) <= 500 for chunk in chunks))


if __name__ == "__main__":
    unittest.main()
