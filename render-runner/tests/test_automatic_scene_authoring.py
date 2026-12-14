import hashlib
import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "render-runner"))

from PIL import Image, ImageDraw

from automatic_scene_authoring import (
    _apply_visual_revision_plan,
    _make_vertical_variant,
    _use_saved_background_checkpoint,
    prepare_automatic_owned_animation,
)
from untraced_2d_engine.rig_assembler import build_character_rig_layout
from untraced_2d_engine.character_asset_pipeline import REQUIRED_CHARACTER_ASSET_PARTS
from untraced_2d_engine.procedural_art import build_image_less_project


def png_bytes(size=(120, 160), transparent=True):
    image = Image.new("RGBA", size, (0, 0, 0, 0) if transparent else (40, 60, 90, 255))
    draw = ImageDraw.Draw(image)
    draw.ellipse((size[0] * 0.2, size[1] * 0.1, size[0] * 0.8, size[1] * 0.9), fill=(210, 180, 160, 255))
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def sha(data):
    return hashlib.sha256(data).hexdigest()


class FakeResponse:
    def __init__(self, content, content_type):
        self.content = content
        self.ok = True
        self.headers = {"content-type": content_type}

    def json(self):
        return json.loads(self.content.decode("utf-8"))


class FakeSession:
    def __init__(self, assets):
        self.assets = assets

    def get(self, url, headers=None, params=None, timeout=None):
        if "scene" in params:
            return FakeResponse(png_bytes((720, 1280), transparent=False), "image/png")
        key = (params["asset_type"], params["asset_name"])
        content = self.assets[key]
        mime = "application/json" if key[0] == "manifest" else "image/png"
        return FakeResponse(content, mime)


class AutomaticSceneAuthoringTests(unittest.TestCase):
    def test_historical_theme_uses_local_period_safe_plate_without_mutating_drive_checkpoint(self):
        self.assertFalse(_use_saved_background_checkpoint("historical_ancient", "background_only"))
        self.assertTrue(_use_saved_background_checkpoint("modern_urban", "background_only"))
        self.assertFalse(_use_saved_background_checkpoint("dark_horror", "procedural"))

    def test_vertical_expression_variant_preserves_canvas_and_alpha(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "mouth.png"
            destination = root / "mouth_open.png"
            source.write_bytes(png_bytes())
            _make_vertical_variant(source, destination, 2.0)
            with Image.open(source) as original, Image.open(destination) as variant:
                self.assertEqual(original.size, variant.size)
                self.assertEqual(variant.mode, "RGBA")
                self.assertEqual(variant.getchannel("A").getextrema()[0], 0)
                self.assertGreater(variant.getchannel("A").getbbox()[3] - variant.getchannel("A").getbbox()[1],
                                   original.getchannel("A").getbbox()[3] - original.getchannel("A").getbbox()[1])

    def test_visual_feedback_revision_is_applied_to_source_scene_before_compile(self):
        project = {
            "render": {"revision_feedback": {"plan": {
                "summary": "Make the corridor darker and slow the reveal",
                "scene_changes": [{
                    "scene_id": "scene_001",
                    "visual_change": "deeper shadows and a flickering ceiling light",
                    "action_change": "the character pauses before turning",
                    "camera_change": "a slower push-in",
                    "timing_change": "hold the reveal a little longer",
                }],
                "audio_changes": [],
            }}},
            "production": {"scenes": [{
                "scene": 1,
                "visual_description": "A deserted corridor",
                "action": "The character walks",
                "camera": "eye-level",
            }]},
        }
        count, summary = _apply_visual_revision_plan(project)
        scene = project["production"]["scenes"][0]
        self.assertEqual(count, 1)
        self.assertIn("deeper shadows", scene["visual_description"])
        self.assertIn("pauses before turning", scene["action"])
        self.assertIn("slower push-in", scene["camera"])
        self.assertIn("hold the reveal", scene["continuity_notes"])
        self.assertEqual(summary, "Make the corridor darker and slow the reveal")

    def test_visual_revision_refuses_to_silently_ignore_audio_changes(self):
        project = {
            "render": {"revision_feedback": {"plan": {
                "scene_changes": [],
                "audio_changes": [{"scene_id": "scene_001", "sync_change": "align the spoken line"}],
            }}},
            "production": {"scenes": []},
        }
        from automatic_scene_authoring import AutomaticSceneAuthoringError
        with self.assertRaisesRegex(AutomaticSceneAuthoringError, "Voice regeneration is required"):
            _apply_visual_revision_plan(project)

    def test_compiles_saved_telegram_scene_with_private_rig_and_separate_background(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            assets = {}
            reference = png_bytes()
            assets[("reference", "character_reference")] = reference
            character_root = root / "rig"
            character_root.mkdir()
            for part_id in REQUIRED_CHARACTER_ASSET_PARTS:
                part_data = png_bytes((100, 120))
                (character_root / (part_id + ".png")).write_bytes(part_data)
                assets[("rig_part", part_id)] = part_data
            layout = build_character_rig_layout("hero", character_root)
            part_entries = [
                {"id": part_id, "filename": part_id + ".png", "sha256": sha(assets[("rig_part", part_id)])}
                for part_id in REQUIRED_CHARACTER_ASSET_PARTS
            ]
            manifest = {
                "schema_version": 2,
                "character_id": "hero",
                "identity_lock": True,
                "reference_sha256": sha(reference),
                "assets": part_entries,
                "rig": layout["rig"],
                "ik_chains": layout["ik_chains"],
                "rig_layout": {"schema_version": 1, "helper_anchor_count": 4, "visual_qc_required": False},
                "visual_qc": {"status": "deferred", "reason": "preview_first_production", "automated": False},
            }
            manifest_data = json.dumps(manifest).encode("utf-8")
            assets[("manifest", "character_asset_manifest")] = manifest_data
            pack = {
                "status": "manual_review",
                "reference": {"drive_file_id": "reference-id", "sha256": sha(reference)},
                "rig_parts": {
                    part_id: {"drive_file_id": "part-" + part_id, "sha256": sha(assets[("rig_part", part_id)])}
                    for part_id in REQUIRED_CHARACTER_ASSET_PARTS
                },
                "manifest": {"drive_file_id": "manifest-id", "sha256": sha(manifest_data)},
            }
            project = {
                "project_id": "project_horror_test_123456",
                "owner_user_id": "12345",
                "topic": "The abandoned station",
                "production": {
                    "character_bible": {
                        "visual_style": "cinematic 2D anime horror",
                        "characters": [{
                            "id": "hero", "character_id": "hero", "name": "Mira",
                            "face_and_hair": "long dark hair, expressive eyes",
                            "body_and_posture": "slim build, cautious posture",
                            "fixed_costume": "dark blue jacket",
                            "distinctive_details": "silver pendant",
                        }],
                    },
                    "character_asset_generation": {"status": "ready"},
                    "character_assets": {"hero": pack},
                    "scenes": [{
                        "scene": 1,
                        "drive_file_id": "scene-image-drive-id",
                        "image_role": "background_only",
                        "qc": {"status": "deferred"},
                        "visual_description": "Mira walks along a deserted railway platform at night in heavy rain and fog",
                        "narration_beat": "Mira hears footsteps behind her.",
                        "action": "Mira walks slowly and turns toward the sound",
                        "emotion": "afraid and alert",
                        "camera": "slow push in",
                        "character_ids": ["hero"],
                        "duration_seconds": 6,
                    }],
                },
            }
            result = prepare_automatic_owned_animation(
                project, worker_url="https://worker.example", token="test-token",
                session=FakeSession(assets),
            )
            animation = result["animation_project"]
            self.assertEqual(len(animation["scenes"]), 1)
            self.assertEqual(animation["scenes"][0]["sprites"][0]["character_id"], "hero")
            self.assertEqual(animation["scenes"][0]["background"], "backgrounds/scene_001.png")
            self.assertIn("characters/hero/eyes_closed.png", result["generated_backgrounds"])
            self.assertIn("characters/hero/mouth_half.png", result["generated_backgrounds"])
            self.assertIn("characters/hero/mouth_open.png", result["generated_backgrounds"])
            self.assertIn("backgrounds/scene_001.png", result["generated_backgrounds"])
            self.assertEqual(result["character_count"], 1)
            self.assertEqual(result["background_count"], 1)
            self.assertEqual(animation["automatic_scene_authoring"]["background_provider"], "private_drive_background_only")
            self.assertEqual(animation["automatic_scene_authoring"]["background_drive_scene_count"], 1)
            self.assertEqual(len(result["animation_drive_assets"]), 18)
            self.assertFalse(animation["automatic_scene_authoring"]["slideshow_fallback"])

            # A location lock must reuse the same background plate across different shots.
            location_project = json.loads(json.dumps(project))
            location_project["production"]["character_bible"]["locations"] = [{
                "id": "LOC_01", "name": "Vasant College rooftop",
                "fixed_visual_details": "Concrete college rooftop, iron railing, library wall, cool moonlight.",
            }]
            for item in location_project["production"]["scenes"]:
                item["location"] = "LOC_01"
            second_scene = dict(location_project["production"]["scenes"][0])
            second_scene.update({
                "scene": 2,
                "visual_description": "Mira examines a notebook beside the same rooftop railing",
                "narration_beat": "Mira opens the notebook.",
                "action": "Mira opens the notebook carefully",
            })
            location_project["production"]["scenes"].append(second_scene)
            location_result = prepare_automatic_owned_animation(
                location_project, worker_url="https://worker.example", token="test-token",
                session=FakeSession(assets),
            )
            location_scenes = location_result["animation_project"]["scenes"]
            self.assertEqual(len(location_scenes), 2)
            self.assertEqual(location_scenes[0]["background"], location_scenes[1]["background"])
            self.assertEqual(
                len([key for key in location_result["generated_backgrounds"] if key.startswith("backgrounds/")]),
                1,
            )

            # Quota-free mode must still prefer the already-saved, hash-checkpointed
            # private rig pack, and must not require a scene image checkpoint.
            quota_project = json.loads(json.dumps(project))
            quota_project["production"]["render_engine_mode"] = "quota_free_procedural"
            quota_project["production"]["character_asset_generation"] = {
                "status": "paused_daily_neuron_limit"
            }
            quota_scene = quota_project["production"]["scenes"][0]
            # A QC-checkpointed background-only image remains reusable even
            # though the scene image provider is paused by quota.
            quota_result = prepare_automatic_owned_animation(
                quota_project, worker_url="https://worker.example", token="test-token",
                session=FakeSession(assets),
            )
            quota_animation = quota_result["animation_project"]
            self.assertEqual(
                quota_animation["automatic_scene_authoring"]["character_mode"],
                "reused_private_drive_rigs",
            )
            self.assertTrue(quota_animation["automatic_scene_authoring"]["quota_free_scene_backgrounds"])
            self.assertEqual(quota_animation["automatic_scene_authoring"]["background_provider"], "private_drive_background_only")
            self.assertEqual(quota_animation["automatic_scene_authoring"]["background_drive_scene_count"], 1)
            self.assertEqual(quota_result["character_count"], 1)
            self.assertEqual(len(quota_result["animation_drive_assets"]), 18)
            self.assertEqual(quota_animation["scenes"][0]["sprites"][0]["character_id"], "hero")
            self.assertEqual(quota_scene["image_role"], "background_only")
            self.assertEqual(project["production"]["scenes"][0]["image_role"], "background_only")


    def test_quota_free_renderer_reuses_locked_location_backgrounds(self):
        project = {
            "project_id": "project_location_lock_123456",
            "owner_user_id": "12345",
            "topic": "College mystery",
            "production": {
                "render_engine_mode": "quota_free_procedural",
                "character_bible": {
                    "visual_style": "cinematic 2D anime",
                    "characters": [{
                        "id": "hero", "name": "Mira",
                        "face_and_hair": "long dark hair",
                        "body_and_posture": "slim cautious posture",
                        "fixed_costume": "navy jacket",
                    }],
                    "locations": [{
                        "id": "LOC_01", "name": "Vasant College rooftop",
                        "fixed_visual_details": "Concrete rooftop, iron railing, library wall, cool moonlight.",
                    }],
                },
                "character_asset_generation": {"status": "not_started"},
                "scenes": [
                    {
                        "scene": 1, "image_prompt": "Mira waits beside the rooftop railing",
                        "narration_beat": "Mira hears a sound.",
                        "visual_description": "Mira waits beside the rooftop railing",
                        "character_ids": ["hero"], "location": "LOC_01",
                        "duration_seconds": 5,
                    },
                    {
                        "scene": 2, "image_prompt": "Mira opens a notebook on the rooftop",
                        "narration_beat": "Mira finds a coded note.",
                        "visual_description": "Mira opens a notebook on the rooftop",
                        "character_ids": ["hero"], "location": "LOC_01",
                        "duration_seconds": 5,
                    },
                ],
            },
        }
        authored = prepare_automatic_owned_animation(
            project, worker_url="", token="", session=None,
        )["animation_project"]
        with TemporaryDirectory() as directory:
            rendered = build_image_less_project(authored, Path(directory))
        scenes = rendered["scenes"]
        self.assertEqual(scenes[0]["background"], scenes[1]["background"])
        self.assertEqual(scenes[0]["background_layers"], scenes[1]["background_layers"])
        self.assertEqual(scenes[0]["environment"], scenes[1]["environment"])

    def test_quota_free_procedural_mode_builds_local_animation_without_provider_rigs(self):
        project = {
            "project_id": "project_procedural_test_123456",
            "owner_user_id": "12345",
            "topic": "The abandoned station",
            "production": {
                "render_engine_mode": "quota_free_procedural",
                "character_bible": {
                    "visual_style": "cinematic 2D anime horror",
                    "characters": [{
                        "id": "hero",
                        "name": "Mira",
                        "face_and_hair": "long dark hair, expressive eyes",
                        "body_and_posture": "slim build, cautious posture",
                        "fixed_costume": "dark blue jacket",
                        "distinctive_details": "silver pendant",
                    }],
                },
                "character_asset_generation": {"status": "paused_daily_neuron_limit"},
                "scenes": [{
                    "scene": 1,
                    "visual_description": "Mira walks along a deserted railway platform at night in heavy rain and fog",
                    "narration_beat": "Mira hears footsteps behind her.",
                    "action": "Mira walks slowly and turns toward the sound",
                    "emotion": "afraid and alert",
                    "camera": "slow push in",
                    "character_ids": ["hero"],
                    "duration_seconds": 5.5,
                    # Existing approved image checkpoint is intentionally absent:
                    # procedural mode must not depend on it or modify it.
                }],
            },
        }
        result = prepare_automatic_owned_animation(
            project, worker_url="", token="", session=None,
        )
        animation = result["animation_project"]
        self.assertTrue(animation["image_less_mode"])
        self.assertNotIn("image_less_generated", animation)
        self.assertNotIn("rig", animation["characters"]["hero"])
        self.assertEqual(animation["scenes"][0]["character_ids"], ["hero"])
        self.assertEqual(animation["scenes"][0]["duration_seconds"], 5.5)
        # The render worker rebuilds the procedural assets in its own workspace.
        # Verify those paths exist there, rather than leaking authoring-temp paths.
        with TemporaryDirectory() as render_directory:
            rendered_plan = build_image_less_project(animation, Path(render_directory))
            self.assertTrue(rendered_plan["image_less_generated"])
            self.assertEqual(rendered_plan["image_generation_provider"], "none")
            self.assertEqual(rendered_plan["scenes"][0]["sprites"][0]["character_id"], "hero")
            self.assertEqual(rendered_plan["scenes"][0]["duration"], 5.5)
            for part in rendered_plan["characters"]["hero"]["rig"]:
                self.assertTrue((Path(render_directory) / part["asset"]).is_file())
        self.assertEqual(result["animation_drive_assets"], {})
        self.assertEqual(result["generated_backgrounds"], {})
        self.assertEqual(result["character_count"], 1)
        self.assertEqual(
            animation["automatic_scene_authoring"]["visual_qc"],
            "structural_only",
        )
        self.assertTrue(animation["automatic_scene_authoring"]["final_visual_review_required"])
        self.assertFalse(animation["automatic_scene_authoring"]["slideshow_fallback"])


if __name__ == "__main__":
    unittest.main()
