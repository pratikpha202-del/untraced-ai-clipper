"""Tests for lazy Mithi setup in the scheduled D1 render queue."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "render-runner"))

from poll_d1_render_queue import project_has_character_dialogue


class MithiRuntimeSetupTests(unittest.TestCase):
    def test_detects_nonempty_character_dialogue(self):
        project = {
            "production": {
                "scenes": [
                    {"scene": 1, "dialogues": [{"speaker_id": "CHAR_01", "text": "नमस्कार!"}]}
                ]
            }
        }
        self.assertTrue(project_has_character_dialogue(project))

    def test_skips_empty_or_missing_dialogue(self):
        self.assertFalse(project_has_character_dialogue({}))
        self.assertFalse(project_has_character_dialogue({"production": {"scenes": []}}))
        self.assertFalse(project_has_character_dialogue({
            "production": {"scenes": [{"dialogues": [{"text": "   "}]}]}
        }))

    def test_ignores_malformed_scene_and_line_entries(self):
        self.assertFalse(project_has_character_dialogue({
            "production": {"scenes": [None, {"dialogues": [None, "not-a-line"]}]}
        }))


if __name__ == "__main__":
    unittest.main()
