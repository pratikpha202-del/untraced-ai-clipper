import tempfile
import unittest
from pathlib import Path

from services.character_library import inspect_character_library


class CharacterLibraryTests(unittest.TestCase):
    def test_reports_references_usage_and_missing_assets_read_only(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "characters").mkdir()
            (root / "characters" / "hero.png").write_bytes(b"image")
            manifest = {
                "characters": {
                    "hero": {
                        "description": "A recurring lead",
                        "reference_images": ["characters/hero.png", "characters/missing.png"],
                    },
                    "friend": {"reference_images": ["characters/hero.png"]},
                },
                "scenes": [
                    {"character_ids": ["hero", "friend"]},
                    {"character_ids": ["hero"]},
                ],
            }
            result = inspect_character_library(manifest, root)
            self.assertEqual(result["character_count"], 2)
            self.assertEqual(result["reference_count"], 3)
            self.assertEqual(result["missing_count"], 1)
            self.assertEqual(result["duplicate_count"], 1)
            self.assertEqual(result["characters"][0]["scene_usage"], 2)
            self.assertEqual(result["characters"][0]["references"][0]["status"], "available")
            self.assertEqual(result["characters"][0]["references"][1]["status"], "missing")
            self.assertTrue((root / "characters" / "hero.png").is_file())

    def test_rejects_path_escape_and_unsupported_file_type(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "notes.txt").write_text("not an image")
            result = inspect_character_library({
                "characters": {
                    "bad": {"reference_images": ["../outside.png", "notes.txt"]}
                }
            }, root)
            statuses = [ref["status"] for ref in result["characters"][0]["references"]]
            self.assertEqual(statuses, ["unsafe_path", "unsupported_type"])

    def test_missing_character_registry_is_empty(self):
        with tempfile.TemporaryDirectory() as temp:
            result = inspect_character_library({}, temp)
            self.assertEqual(result["character_count"], 0)
            self.assertEqual(result["reference_count"], 0)


if __name__ == "__main__":
    unittest.main()
