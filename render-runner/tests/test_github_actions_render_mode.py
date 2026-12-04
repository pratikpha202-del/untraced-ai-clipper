"""Regression tests for the GitHub Actions render-mode safety gate."""
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from github_actions_render import _resolve_render_mode


class RenderModeTests(unittest.TestCase):
    def test_animation_required_without_manifest_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "Refusing slideshow fallback"):
            _resolve_render_mode({"animation_required": True})

    def test_complete_animation_manifest_selects_owned_renderer(self):
        self.assertEqual(
            _resolve_render_mode({
                "animation_required": True,
                "animation_project": {"scenes": [{"duration": 7, "sprites": []}]},
                "animation_assets": {"bg.png": "telegram-file-id"},
            }),
            "owned_2d_animation",
        )

    def test_legacy_projects_keep_existing_slideshow_path(self):
        self.assertEqual(_resolve_render_mode({"scenes": [{"scene": 1}]}), "legacy_slideshow")

    def test_partial_manifest_fails_closed_when_animation_required(self):
        with self.assertRaisesRegex(ValueError, "Refusing slideshow fallback"):
            _resolve_render_mode({
                "animation_required": True,
                "animation_project": {"scenes": []},
            })


if __name__ == "__main__":
    unittest.main()
