import sys
import unittest
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "render-runner"))

from poll_d1_render_queue import (
    build_render_payload_project,
    can_auto_author_owned_animation,
    has_owned_rig_assets,
    is_background_only_qc_eligible,
    is_render_queue_status_eligible,
    is_quota_free_background_recovery_eligible,
    has_missing_required_render_variant,
    pending_render_variants,
    validate_telegram_preview_delivery,
    required_render_aspects,
    render_aspects_for_project,
)


class RenderQueuePayloadTests(unittest.TestCase):

    def test_preview_delivery_accepts_vertical_and_horizontal_approval_previews(self):
        validate_telegram_preview_delivery([
            {"aspect": "9:16", "telegram_video_file_id": "vertical"},
            {"aspect": "16:9", "telegram_video_file_id": "horizontal"},
        ])


    def test_preview_delivery_accepts_private_drive_links_for_large_mp4s(self):
        validate_telegram_preview_delivery([
            {
                "aspect": "9:16",
                "delivery_method": "private_drive_link",
                "drive_view_url": "https://drive.google.com/file/d/short-id/view",
                "telegram_message_id": 101,
            },
            {
                "aspect": "16:9",
                "delivery_method": "private_drive_link",
                "drive_view_url": "https://drive.google.com/file/d/long-id/view",
                "telegram_message_id": 102,
            },
        ])

    def test_preview_delivery_rejects_drive_link_without_review_message(self):
        with self.assertRaisesRegex(RuntimeError, "missing its link or Telegram review message"):
            validate_telegram_preview_delivery([
                {
                    "aspect": "9:16",
                    "delivery_method": "private_drive_link",
                    "drive_view_url": "https://drive.google.com/file/d/short-id/view",
                },
            ])

    def test_preview_delivery_rejects_entry_without_video_or_drive_link(self):
        with self.assertRaisesRegex(RuntimeError, "missing its uploaded video file ID"):
            validate_telegram_preview_delivery([
                {"aspect": "9:16", "telegram_message_id": 101},
            ])

    def test_preview_delivery_accepts_vertical_only(self):
        validate_telegram_preview_delivery([
            {"aspect": "9:16", "telegram_video_file_id": "vertical"},
        ])

    def test_preview_delivery_rejects_missing_vertical_preview(self):
        with self.assertRaisesRegex(RuntimeError, "exactly one 9:16"):
            validate_telegram_preview_delivery([
                {"aspect": "16:9", "telegram_video_file_id": "horizontal"},
            ])

    def test_preview_delivery_rejects_duplicate_or_unsupported_formats(self):
        with self.assertRaisesRegex(RuntimeError, "duplicate"):
            validate_telegram_preview_delivery([
                {"aspect": "9:16"}, {"aspect": "9:16"},
            ])
        with self.assertRaisesRegex(RuntimeError, "unsupported"):
            validate_telegram_preview_delivery([
                {"aspect": "9:16"}, {"aspect": "4:5"},
            ])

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
        self.assertTrue(is_render_queue_status_eligible("awaiting_video_approval", "rendering", stale_render=True))
        self.assertFalse(is_render_queue_status_eligible("awaiting_video_approval", "delivered_for_approval"))

    def test_stale_partial_approval_render_is_reclaimed_when_one_variant_is_missing(self):
        variants = {
            "9:16": {"status": "uploaded", "drive_file_id": "existing-short"},
            "16:9": {"status": "pending"},
        }
        self.assertTrue(has_missing_required_render_variant(variants))
        self.assertTrue(is_render_queue_status_eligible(
            "awaiting_video_approval", "rendering", stale_render=True, variants=variants,
        ))
        complete = {
            "9:16": {"drive_file_id": "short"},
            "16:9": {"drive_file_id": "long"},
        }
        self.assertFalse(has_missing_required_render_variant(complete))
        self.assertFalse(is_render_queue_status_eligible(
            "awaiting_video_approval", "rendering", stale_render=True, variants=complete,
        ))

    def test_all_stale_render_sql_predicates_allow_either_missing_variant(self):
        source_path = Path(__file__).resolve().parents[1] / "poll_d1_render_queue.py"
        source = source_path.read_text(encoding="utf-8")
        stale_and_pair = r'''COALESCE\(json_extract\((?:p\.)?project_json, '\$\.render\.variants\."9:16"\.drive_file_id'\), ''\)\s*=\s*''\s+AND\s+COALESCE\(json_extract\((?:p\.)?project_json, '\$\.render\.variants\."16:9"\.drive_file_id'\)'''
        self.assertIsNone(re.search(stale_and_pair, source))

    def test_retry_marks_variants_pending_without_discarding_existing_drive_checkpoint(self):
        pending = pending_render_variants({
            "9:16": {"status": "uploaded", "drive_file_id": "existing-short", "size_mb": 24},
            "16:9": {"status": "pending"},
        })
        self.assertEqual(pending["9:16"]["status"], "pending")
        self.assertEqual(pending["9:16"]["drive_file_id"], "existing-short")
        self.assertEqual(pending["9:16"]["size_mb"], 24)
        self.assertEqual(pending["16:9"]["status"], "pending")
        self.assertNotIn("drive_file_id", pending["16:9"])

    def test_failed_images_ready_project_can_be_retried_without_reopening_active_or_delivered_jobs(self):
        self.assertTrue(is_render_queue_status_eligible("images_ready", "failed"))
        self.assertTrue(is_render_queue_status_eligible("images_ready", "queued"))
        self.assertFalse(is_render_queue_status_eligible("awaiting_video_approval", "failed"))
        self.assertFalse(is_render_queue_status_eligible("awaiting_video_approval", "rendering"))
    def test_background_only_empty_character_bible_can_auto_author_without_enabled_flag(self):
        production = {
            "image_generation_mode": "background_only",
            "animation_auto_authoring": {"enabled": None},
            "character_bible": {"characters": []},
            "scenes": [{
                "scene": 1, "drive_file_id": "saved-bg", "image_role": "background_only",
                "qc": {"status": "deferred"},
            }],
        }
        self.assertTrue(can_auto_author_owned_animation(production))
        self.assertFalse(can_auto_author_owned_animation({
            **production,
            "animation_auto_authoring": {"enabled": False},
        }))

    def test_blocked_background_only_render_can_be_reclaimed_only_when_stale(self):
        self.assertTrue(is_render_queue_status_eligible(
            "images_ready", "blocked", stale_render=True
        ))
        self.assertFalse(is_render_queue_status_eligible(
            "images_ready", "blocked", stale_render=False
        ))

    def test_background_only_empty_bible_is_normalized_only_in_private_render_payload(self):
        source = {
            "project_id": "background-only-empty-bible",
            "owner_user_id": "12345",
            "voice": {"file_id": "voice-file"},
            "production": {
                "image_generation_mode": "background_only",
                "animation_auto_authoring": {"enabled": None},
                "character_bible": {"characters": []},
                "scenes": [{
                    "scene": 1, "drive_file_id": "saved-bg", "image_role": "background_only",
                    "qc": {"status": "deferred"}, "image_prompt": "Ancient underwater city",
                }],
            },
        }
        payload = build_render_payload_project(source)
        self.assertEqual(payload["production"]["animation_auto_authoring"]["enabled"], True)
        self.assertIsNone(source["production"]["animation_auto_authoring"]["enabled"])
        self.assertEqual(payload["production"]["character_bible"]["characters"], [])
        self.assertTrue(can_auto_author_owned_animation(payload["production"]))

    def test_private_drive_rig_assets_count_as_owned_rig_assets(self):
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
        self.assertEqual(payload_project["production"]["scenes"], source["production"]["scenes"])
        self.assertEqual(payload_project["production"]["scenes"][0]["qc"]["status"], "passed")

    def test_approved_script_language_survives_queue_handoff_without_exporting_script_text(self):
        source = {
            "project_id": "language-project",
            "script": {"status": "approved", "language": "Marathi", "script": "PRIVATE APPROVED STORY TEXT"},
            "voice": {"file_id": "voice-file"},
            "production": {"scenes": []},
        }
        payload = build_render_payload_project(source)
        self.assertEqual(payload["script"], {"language": "Marathi"})
        self.assertNotIn("PRIVATE APPROVED STORY TEXT", str(payload))

    def test_automatic_authoring_inputs_survive_queue_handoff(self):
        source_scene = {
            "scene": 1, "drive_file_id": "background-drive", "image_role": "background_only",
            "image_prompt": "Ancient gurukul courtyard", "narration_beat": "The lesson begins",
            "duration_seconds": 12, "qc": {"status": "deferred"},
        }
        source = {
            "project_id": "project-auto", "owner_user_id": "12345", "topic": "Gurukul",
            "voice": {"file_id": "voice-file", "duration_seconds": 600},
            "production": {
                "scenes": [source_scene],
                "image_generation_mode": "background_only",
                "animation_auto_authoring": {"enabled": True},
                "character_bible": {"characters": [{"id": "student", "description": "Student"}]},
                "character_asset_generation": {"status": "ready"},
                "character_assets": {"student": {"manifest": {"drive_file_id": "manifest"}}},
                "animation_scene_authoring": {"scenes": [{"scene": 1}]},
            },
        }
        payload = build_render_payload_project(source)
        self.assertEqual(payload["production"]["scenes"][0], source_scene)
        self.assertEqual(payload["production"]["animation_auto_authoring"], {"enabled": True})
        self.assertEqual(payload["production"]["character_bible"], source["production"]["character_bible"])
        self.assertEqual(payload["production"]["character_assets"], source["production"]["character_assets"])
        self.assertEqual(payload["production"]["animation_scene_authoring"], source["production"]["animation_scene_authoring"])

    def test_ready_character_packs_can_be_auto_authored_without_prebuilt_animation_map(self):
        production = {
            "animation_auto_authoring": {"enabled": True},
            "character_asset_generation": {"status": "ready"},
            "character_bible": {"characters": [{"id": "student"}]},
            "character_assets": {"student": {"manifest": {"drive_file_id": "manifest"}}},
        }
        self.assertTrue(can_auto_author_owned_animation(production))
        self.assertFalse(can_auto_author_owned_animation({**production, "animation_auto_authoring": {"enabled": False}}))

    def test_stale_daily_quota_paused_background_only_project_qualifies_for_quota_free_recovery(self):
        project = {
            "status": "images_generating",
            "script": {"status": "approved"},
            "voice": {"file_id": "voice-file"},
            "images": {"status": "paused_daily_neuron_limit", "qc": {"status": "pending"}},
            "render": {},
            "production": {
                "image_generation_mode": "background_only",
                "animation_auto_authoring": {"enabled": True},
                "character_bible": {"characters": [{"id": "lead"}]},
                "scenes": [{"scene": 1, "image_prompt": "Keep this approved prompt"}],
            },
        }
        self.assertTrue(is_quota_free_background_recovery_eligible(project))
        payload = build_render_payload_project({
            **project,
            "project_id": "quota-paused-project",
            "owner_user_id": "12345",
        })
        self.assertEqual(payload["production"]["render_engine_mode"], "quota_free_procedural")
        self.assertEqual(payload["production"]["scenes"][0]["image_prompt"], "Keep this approved prompt")
        self.assertTrue(can_auto_author_owned_animation(payload["production"]))

    def test_stale_quota_paused_awaiting_video_approval_project_is_recovered_without_scene_images(self):
        project = {
            "status": "awaiting_video_approval",
            "script": {"status": "approved"},
            "voice": {"file_id": "voice-file"},
            "images": {"status": "paused_daily_neuron_limit", "qc": {"status": "pending"}},
            "render": {"status": "rendering", "variants": {"9:16": {"status": "pending"}, "16:9": {"status": "pending"}}},
            "production": {
                "image_generation_mode": "background_only",
                "animation_auto_authoring": {"enabled": None},
                "character_bible": {"characters": [{"id": "lead"}]},
                "scenes": [{"scene": 1, "image_prompt": "Keep approved prompt"}],
            },
        }
        self.assertTrue(is_quota_free_background_recovery_eligible(project))
        payload = build_render_payload_project(project)
        self.assertEqual(payload["production"]["render_engine_mode"], "quota_free_procedural")
        self.assertTrue(can_auto_author_owned_animation(payload["production"]))
        self.assertEqual(payload["production"]["scenes"][0]["image_prompt"], "Keep approved prompt")
        self.assertEqual(project["render"]["status"], "rendering")

    def test_quota_paused_background_project_recovers_after_failed_render_returns_it_to_images_ready(self):
        project = {
            "status": "images_ready",
            "script": {"status": "approved"},
            "voice": {"file_id": "voice-file"},
            "images": {"status": "paused_daily_neuron_limit", "qc": {"status": "pending"}},
            "render": {"status": "failed"},
            "production": {
                "image_generation_mode": "background_only",
                "character_bible": {"characters": [{"id": "lead"}]},
                "scenes": [{"scene": 1, "image_prompt": "Preserve approved prompt"}],
            },
        }
        self.assertTrue(is_quota_free_background_recovery_eligible(project))
        payload = build_render_payload_project({
            **project, "project_id": "recovered-images-ready", "owner_user_id": "12345"
        })
        self.assertEqual(payload["production"]["render_engine_mode"], "quota_free_procedural")
        self.assertEqual(payload["production"]["scenes"][0]["image_prompt"], "Preserve approved prompt")
        self.assertTrue(can_auto_author_owned_animation(payload["production"]))

    def test_legacy_quota_paused_background_project_without_auto_authoring_flag_is_recovered(self):
        project = {
            "status": "images_generating",
            "script": {"status": "approved"},
            "voice": {"file_id": "voice-file"},
            "images": {"status": "paused_daily_neuron_limit"},
            "render": {},
            "production": {
                "image_generation_mode": "background_only",
                "character_bible": {"characters": [{"id": "lead"}]},
                "scenes": [{"scene": 1, "image_prompt": "Preserve approved prompt"}],
            },
        }
        self.assertTrue(is_quota_free_background_recovery_eligible(project))
        payload = build_render_payload_project({
            **project, "project_id": "legacy-quota-project", "owner_user_id": "12345"
        })
        self.assertEqual(payload["production"]["render_engine_mode"], "quota_free_procedural")
        self.assertTrue(can_auto_author_owned_animation(payload["production"]))
        self.assertEqual(payload["production"]["scenes"][0]["image_prompt"], "Preserve approved prompt")

    def test_quota_free_recovery_fails_closed_for_non_background_or_unapproved_inputs(self):
        base = {
            "status": "images_generating",
            "script": {"status": "approved"},
            "voice": {"file_id": "voice-file"},
            "images": {"status": "paused_daily_neuron_limit"},
            "production": {
                "image_generation_mode": "background_only",
                "animation_auto_authoring": {"enabled": True},
                "character_bible": {"characters": [{"id": "lead"}]},
                "scenes": [{"scene": 1}],
            },
        }
        self.assertFalse(is_quota_free_background_recovery_eligible({
            **base, "production": {**base["production"], "image_generation_mode": "full_scene"}
        }))
        self.assertFalse(is_quota_free_background_recovery_eligible({
            **base, "production": {**base["production"], "animation_auto_authoring": {"enabled": False}}
        }))
        self.assertFalse(is_quota_free_background_recovery_eligible({
            **base, "production": {**base["production"], "character_bible": {"characters": []}}
        }))
        self.assertFalse(is_quota_free_background_recovery_eligible({
            **base, "script": {"status": "rejected"}
        }))
        self.assertFalse(is_quota_free_background_recovery_eligible({
            **base, "render": {"status": "rendering"}
        }))
        self.assertFalse(is_quota_free_background_recovery_eligible({
            **base, "images": {"status": "generating"}
        }))
        self.assertFalse(is_quota_free_background_recovery_eligible({
            **base, "status": "video_rejected"
        }))

    def test_null_legacy_auto_authoring_flag_is_enabled_only_in_quota_recovery_payload(self):
        source = {
            "project_id": "legacy-null-authoring",
            "owner_user_id": "12345",
            "status": "images_ready",
            "script": {"status": "approved"},
            "voice": {"file_id": "voice-file"},
            "images": {"status": "paused_daily_neuron_limit"},
            "render": {"status": "failed"},
            "production": {
                "image_generation_mode": "background_only",
                "animation_auto_authoring": {"enabled": None},
                "character_bible": {"characters": [{"id": "lead"}]},
                "scenes": [{"scene": 1, "image_prompt": "Preserve approved prompt"}],
            },
        }
        self.assertTrue(is_quota_free_background_recovery_eligible(source))
        payload = build_render_payload_project(source)
        self.assertEqual(payload["production"]["animation_auto_authoring"]["enabled"], True)
        self.assertTrue(can_auto_author_owned_animation(payload["production"]))
        self.assertIsNone(source["production"]["animation_auto_authoring"]["enabled"])

    def test_character_rig_quota_pause_with_saved_background_checkpoints_uses_procedural_recovery(self):
        project = {
            "status": "images_ready",
            "script": {"status": "approved"},
            "voice": {"file_id": "voice-file"},
            "images": {"status": "ready", "qc": {"status": "deferred"}},
            "render": {},
            "production": {
                "image_generation_mode": "background_only",
                "animation_auto_authoring": {"enabled": True},
                "character_bible": {"characters": [{"id": "lead"}]},
                "character_asset_generation": {"status": "paused_daily_neuron_limit"},
                "scenes": [
                    {"scene": i, "drive_file_id": f"scene-{i}", "qc": {"status": "deferred"},
                     "image_prompt": f"Approved scene {i}"}
                    for i in range(1, 48)
                ],
            },
        }
        self.assertTrue(is_quota_free_background_recovery_eligible(project))
        payload = build_render_payload_project({
            **project, "project_id": "character-quota-project", "owner_user_id": "12345"
        })
        self.assertEqual(payload["production"]["render_engine_mode"], "quota_free_procedural")
        self.assertEqual(len(payload["production"]["scenes"]), 47)
        self.assertEqual(payload["production"]["scenes"][0]["drive_file_id"], "scene-1")
        self.assertTrue(can_auto_author_owned_animation(payload["production"]))

    def test_quota_free_procedural_authoring_requires_character_bible(self):
        production = {
            "animation_auto_authoring": {"enabled": True},
            "render_engine_mode": "quota_free_procedural",
            "character_bible": {"characters": [{"id": "student"}]},
        }
        self.assertTrue(can_auto_author_owned_animation(production))
        self.assertFalse(can_auto_author_owned_animation({**production, "character_bible": {"characters": []}}))

    def test_legacy_background_only_auto_authoring_recovers_procedural_mode(self):
        source = {
            "project_id": "project-background-only",
            "owner_user_id": "12345",
            "voice": {"file_id": "voice-file"},
            "production": {
                "image_generation_mode": "background_only",
                "animation_auto_authoring": {"enabled": True},
                "character_bible": {"characters": [{"id": "student"}]},
                "character_asset_generation": {"status": "ready"},
                "scenes": [
                    {"scene": 1, "drive_file_id": "saved-background", "image_role": "background_only",
                     "qc": {"status": "deferred"}}
                ],
            },
        }
        payload = build_render_payload_project(source)
        self.assertEqual(payload["production"]["render_engine_mode"], "quota_free_procedural")
        self.assertTrue(can_auto_author_owned_animation(payload["production"]))
        self.assertEqual(payload["production"]["scenes"][0]["drive_file_id"], "saved-background")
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


    def test_story_long_form_profile_requires_only_horizontal_youtube_output(self):
        project = {
            "content_mode": "story_long_form",
            "output_profile": {
                "kind": "youtube_long_video",
                "aspect_ratio": "16:9",
                "target": "youtube",
                "required_aspects": ["16:9"],
            },
        }
        required = required_render_aspects(project)
        self.assertEqual(required, ["16:9"])
        self.assertEqual(render_aspects_for_project(project), ["16:9"])
        self.assertTrue(has_missing_required_render_variant({}, required))
        self.assertFalse(has_missing_required_render_variant(
            {"16:9": {"drive_file_id": "long-video"}}, required
        ))
        pending = pending_render_variants({}, required)
        self.assertEqual(list(pending), ["16:9"])
        self.assertNotIn("9:16", pending)
        self.assertNotIn("4:5", pending)

    def test_long_form_preview_validation_accepts_only_16_9(self):
        validate_telegram_preview_delivery(
            [{"aspect": "16:9", "telegram_video_file_id": "long"}],
            ["16:9"],
        )
        with self.assertRaisesRegex(RuntimeError, "exactly one 16:9"):
            validate_telegram_preview_delivery(
                [{"aspect": "9:16", "telegram_video_file_id": "short"}],
                ["16:9"],
            )

    def test_legacy_projects_keep_paired_outputs_and_archive_variant(self):
        self.assertEqual(required_render_aspects({}), ["9:16", "16:9"])
        self.assertEqual(render_aspects_for_project({}), ["9:16", "16:9", "4:5"])
        self.assertIn("4:5", pending_render_variants({}))

if __name__ == "__main__":
    unittest.main()

