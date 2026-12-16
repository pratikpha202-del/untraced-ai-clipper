"""Regression tests for narrator-only versus character-animation mode selection."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from render_mode import is_documentary_mode


class DocumentaryModeSelectionTests(unittest.TestCase):
    def test_explicit_narrator_only_without_character_assets_is_documentary(self):
        self.assertTrue(is_documentary_mode({"narrator_only": True, "scenes": [{"scene": 1}]}))
        self.assertTrue(is_documentary_mode({"content_mode": "documentary"}))

    def test_character_animation_manifest_overrides_stale_narrator_only_flag(self):
        production = {
            "narrator_only": True,
            "animation_project": {"scenes": [{"sprites": [{"character_id": "CHAR_01"}]}]},
        }
        self.assertFalse(is_documentary_mode(production))

    def test_auto_authoring_overrides_stale_documentary_flag(self):
        self.assertFalse(is_documentary_mode({
            "content_mode": "documentary",
            "animation_auto_authoring": {"enabled": True},
        }))

    def test_scene_character_or_dialogue_overrides_stale_documentary_flag(self):
        self.assertFalse(is_documentary_mode({
            "narrator_only": True,
            "scenes": [{"characters": ["CHAR_01"]}],
        }))
        self.assertFalse(is_documentary_mode({
            "content_mode": "informational",
            "scenes": [{"dialogues": [{"speaker_id": "CHAR_01", "text": "Hello"}]}],
        }))

    def test_clean_narrator_only_documentary_remains_documentary(self):
        self.assertTrue(is_documentary_mode({
            "narrator_only": True,
            "scenes": [{"scene": 1, "image_prompt": "An ancient temple"}],
        }))


if __name__ == "__main__":
    unittest.main()
