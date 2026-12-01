import tempfile
import unittest
from pathlib import Path

from services.studio_project import create_project, slugify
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
