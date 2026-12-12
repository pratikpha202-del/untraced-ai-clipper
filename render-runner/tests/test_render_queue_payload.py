import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "render-runner"))

from poll_d1_render_queue import (build_render_payload_project, has_owned_rig_assets,\n                                  is_background_only_qc_eligible, is_render_queue_status_eligible)


class RenderQueuePayloadTests(unittest.TestCase):

    def test_background_only_deferred_visual_qc_is_render_eligible(self):
        project = {
            "images": {"qc": {"status": "deferred"}},
            "production": {
                "image_generation_mode": "background_only",
                "scenes": [
                    {"drive_file_id": f"drive-{i}", "qc": {"status": "deferred"}}
                    for i in range(41)
                ],
            },
        }
        self.assertTrue(is_background_only_qc_eligible(project))

    def test_deferred_qc_does_not_bypass_normal_or_failed_qc(self):
        normal = {
            "images": {"qc": {"status": "deferred"}},
            "production": {"image_generation_mode": "full_scene",
                           "scenes": [{"drive_file_id": "x", "qc": {"status": "deferred"}}]},
        }
        failed = {
            "images": {"qc": {"status": "deferred"}},
            "production": {"image_generation_mode": "background_only",
                           "scenes": [{"drive_file_id": "x", "qc": {"status": "failed"}}]},
        }
        self.assertFalse(is_background_only_qc_eligible(normal))
        self.assertFalse(is_background_only_qc_eligible(failed))

    def test_stale_queued_approval_project_can_be_reclaimed_but_active_render_cannot(self):
        self.assertTrue(is_render_queue_status_eligible("awaiting_video_approval", "queued"))
        self.assertFalse(is_render_queue_status_eligible("awaiting_video_approval", "rendering"))
        self.assertFalse(is_render_queue_status_eligible("awaiting_video_approval", "delivered_for_approval"))
\n    def test_private_drive_rig_assets_count_as_owned_rig_assets(self):
        self.assertTrue(has_owned_rig_assets({"animation_drive_assets": {"characters/lead/head.png": {"sha256": "a" * 64}}}))

    def test_telegram_rig_assets_count_as_owned_rig_assets(self):
        self.assertTrue(has_owned_rig_assets({"animation_assets": {"characters/lead/head.png": "telegram-file-id"}}))

    def test_missing_rig_assets_do_not_count_as_ready(self):
        self.assertFalse(has_owned_rig_assets({"animation_drive_assets": {}}))
        self.assertFalse(has_owned_rig_assets({}))

    def test_owned_animation_and_private_asset_checkpoints_survive_queue_handoff(self):
        animation_project = {"title": "Story", "scenes": [{"id": "scene-1", "sprites": []}]}
        animation_assets = {"backgrounds/bg.png": "telegram-file-id"}
        animation_drive_assets = {"characters/lead/head.png": {"character_id": "lead", "sha256": "a" * 64}}
        character_assets = {"lead": {"status": "ready", "manifest": {"drive_file_id": "private-manifest"}}}
        source = {
            "project_id": "project-1",
            "owner_user_id": "12345",
            "topic": "Story",
            "voice": {"file_id": "voice-file"},
            "production": {
                "scenes": [{"scene": 1, "drive_file_id": "scene-drive", "image_file_id": "legacy-image", "qc": {"status": "passed"}}],
                "animation_project": animation_project,
                "animation_assets": animation_assets,
                "animation_drive_assets": animation_drive_assets,
                "character_assets": character_assets,
            },
        }

        payload_project = build_render_payload_project(source)

        self.assertEqual(payload_project["production"]["animation_project"], animation_project)
        self.assertEqual(payload_project["production"]["animation_assets"], animation_assets)
        self.assertEqual(payload_project["production"]["animation_drive_assets"], animation_drive_assets)
        self.assertEqual(payload_project["production"]["character_assets"], character_assets)
        self.assertEqual(payload_project["production"]["scenes"], [
            {"scene": 1, "drive_file_id": "scene-drive", "image_file_id": "legacy-image"}
        ])
        self.assertEqual(source["production"]["scenes"][0]["qc"]["status"], "passed")

    def test_legacy_project_does_not_gain_a_fake_animation_manifest(self):
        payload_project = build_render_payload_project({
            "project_id": "project-2",
            "owner_user_id": "12345",
            "voice": {"file_id": "voice-file"},
            "production": {"scenes": [{"scene": 1, "drive_file_id": "scene-drive"}]},
        })
        self.assertNotIn("animation_project", payload_project["production"])
        self.assertEqual(payload_project["production"]["scenes"][0]["scene"], 1)

    def test_invalid_production_shape_fails_closed(self):
        with self.assertRaises(ValueError):
            build_render_payload_project({"production": "not-an-object"})


if __name__ == "__main__":
    unittest.main()
