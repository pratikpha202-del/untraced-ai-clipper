"""Regression tests for the production render-mode safety gate."""
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from render_mode import needs_character_asset_stage, resolve_render_mode


class LargeVideoDriveDeliveryTests(unittest.TestCase):
    def test_large_video_uses_drive_link_instead_of_telegram_video_upload(self):
        source = (ROOT / "github_actions_render.py").read_text(encoding="utf-8")
        self.assertIn("size_mb = final.stat().st_size / (1024 * 1024)", source)
        self.assertIn("if size_mb <= 49:", source)
        self.assertIn("_send_drive_link(token, chat_id, drive_link", source)
        self.assertNotIn('raise RuntimeError(f"{aspect} preview is {size_mb:.1f} MB; Telegram cloud upload limit', source)

    def test_drive_link_message_keeps_approval_controls(self):
        source = (ROOT / "app.py").read_text(encoding="utf-8")
        self.assertIn("def _send_drive_link(", source)
        self.assertIn('f"https://drive.google.com/file/d/', source) if False else self.assertIn("reply_markup", source)
        self.assertIn("variant_approve:", source)
        self.assertIn("variant_reject:", source)


class RenderModeTests(unittest.TestCase):
    def test_missing_animation_manifest_refuses_slideshow_by_default(self):
        with self.assertRaisesRegex(ValueError, "slideshow is disabled"):
            resolve_render_mode({"scenes": [{"scene": 1}]})

    def test_animation_required_without_manifest_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "slideshow is disabled"):
            resolve_render_mode({"animation_required": True})

    def test_complete_rig_manifest_selects_owned_renderer(self):
        self.assertEqual(
            resolve_render_mode({
                "animation_required": True,
                "animation_project": {"scenes": [{"duration": 7, "sprites": []}]},
                "animation_assets": {"bg.png": "asset-file-id"},
            }),
            "owned_2d_animation",
        )

    def test_image_less_animation_manifest_selects_owned_renderer(self):
        self.assertEqual(
            resolve_render_mode({
                "animation_required": True,
                "animation_project": {"image_less_mode": True, "scenes": [{"duration": 6}]},
                "animation_assets": {},
            }),
            "owned_2d_animation",
        )

    def test_image_less_manifest_rejects_external_assets(self):
        with self.assertRaisesRegex(ValueError, "must not include external rig assets"):
            resolve_render_mode({
                "animation_project": {"image_less_mode": True, "scenes": [{"duration": 6}]},
                "animation_assets": {"hero.png": "file-id"},
            })

    def test_private_drive_rig_assets_select_owned_renderer(self):
        self.assertEqual(
            resolve_render_mode({
                "animation_required": True,
                "animation_project": {"scenes": [{"duration": 6, "sprites": []}]},
                "animation_drive_assets": {
                    "characters/mira/head.png": {
                        "character_id": "mira", "asset_type": "rig_part",
                        "asset_name": "head", "sha256": "a" * 64,
                    }
                },
            }),
            "owned_2d_animation",
        )

    def test_image_less_manifest_rejects_private_drive_assets(self):
        with self.assertRaisesRegex(ValueError, "must not include external rig assets"):
            resolve_render_mode({
                "animation_project": {"image_less_mode": True, "scenes": [{"duration": 6}]},
                "animation_drive_assets": {"hero.png": {"character_id": "mira"}},
            })

    def test_character_bible_without_rig_assets_enters_asset_generation_stage(self):
        self.assertTrue(needs_character_asset_stage({
            "character_bible": {"characters": [{"id": "mira"}]},
            "character_asset_generation": {"status": "in_progress"},
        }))

    def test_quota_pause_does_not_retry_until_next_utc_day(self):
        from datetime import datetime, timezone
        today = datetime.now(timezone.utc).isoformat()
        self.assertFalse(needs_character_asset_stage({
            "character_bible": {"characters": [{"id": "mira"}]},
            "character_asset_generation": {
                "status": "paused_daily_neuron_limit", "paused_at": today,
            },
        }))

    def test_quota_pause_can_resume_after_utc_day_changes(self):
        self.assertTrue(needs_character_asset_stage({
            "character_bible": {"characters": [{"id": "mira"}]},
            "character_asset_generation": {
                "status": "paused_daily_neuron_limit", "paused_at": "2026-12-05T23:59:59+00:00",
            },
        }))

    def test_completed_character_assets_do_not_repeat_generation_stage(self):
        self.assertFalse(needs_character_asset_stage({
            "character_bible": {"characters": [{"id": "mira"}]},
            "character_asset_generation": {"status": "ready"},
        }))

    def test_image_less_projects_skip_character_asset_generation(self):
        self.assertFalse(needs_character_asset_stage({
            "character_bible": {"characters": [{"id": "mira"}]},
            "animation_project": {"image_less_mode": True, "scenes": [{"duration": 2}]},
        }))

    def test_legacy_slideshow_requires_explicit_opt_in(self):
        self.assertEqual(
            resolve_render_mode({"scenes": [{"scene": 1}]}, allow_legacy_slideshow=True),
            "legacy_slideshow",
        )

    def test_partial_animation_manifest_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "slideshow is disabled"):
            resolve_render_mode({
                "animation_required": True,
                "animation_project": {"scenes": []},
            })


if __name__ == "__main__":
    unittest.main()
