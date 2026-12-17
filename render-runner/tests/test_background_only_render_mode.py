import unittest
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "render-runner"))

from render_mode import resolve_render_mode


class BackgroundOnlyRenderModeTests(unittest.TestCase):
    def test_background_only_owned_animation_needs_no_character_rig_assets(self):
        production = {
            "image_generation_mode": "background_only",
            "animation_project": {
                "image_less_mode": True,
                "scenes": [
                    {"id": "scene_001", "background": "backgrounds/scene_001.png", "sprites": []}
                ],
            },
            "animation_assets": {},
            "animation_drive_assets": {},
        }
        self.assertEqual(resolve_render_mode(production), "owned_2d_animation")

    def test_missing_image_less_flag_does_not_silently_enable_legacy_slideshow(self):
        production = {
            "animation_project": {
                "scenes": [{"id": "scene_001", "background": "backgrounds/scene_001.png"}]
            },
            "animation_assets": {},
            "animation_drive_assets": {},
        }
        with self.assertRaisesRegex(ValueError, "No complete owned 2D animation manifest"):
            resolve_render_mode(production)


if __name__ == "__main__":
    unittest.main()
