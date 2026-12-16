import hashlib
import json
import sys
import unittest
from unittest.mock import patch
import requests
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "render-runner"))

from animation_assets import safe_asset_destination, download_private_drive_character_asset, build_private_character_asset_map, attach_private_character_manifests
from untraced_2d_engine.character_asset_pipeline import REQUIRED_CHARACTER_ASSET_PARTS
from telegram_media import telegram_file as _telegram_file



class FakeDownloadResponse:
    def __init__(self, content, headers=None, status=200):
        self.content = content
        self.headers = headers or {}
        self.status_code = status
        self.ok = 200 <= status < 300

    def json(self):
        return {"error": "not_found"}


class FakeDownloadSession:
    def __init__(self, content, content_type):
        self.content = content
        self.content_type = content_type
        self.calls = []

    def get(self, url, *, headers=None, params=None, timeout=None):
        self.calls.append((url, headers, params, timeout))
        return FakeDownloadResponse(self.content, {
            "content-type": self.content_type,
            "x-content-sha256": hashlib.sha256(self.content).hexdigest(),
        })


class Owned2DRenderContractTests(unittest.TestCase):
    def test_telegram_media_download_retries_transient_connection_reset(self):
        class Response:
            status_code = 200

            def __init__(self, payload=None, content=b""):
                self.payload = payload
                self.content = content

            def raise_for_status(self):
                return None

            def json(self):
                return self.payload

            def iter_content(self, chunk_size):
                yield self.content

        with TemporaryDirectory() as directory:
            destination = Path(directory) / "narration.wav"
            responses = [
                requests.ConnectionError("connection reset"),
                Response({"ok": True, "result": {"file_path": "voice/file_1.ogg"}}),
                Response(content=b"voice-data"),
            ]
            with patch("telegram_media.requests.get", side_effect=responses) as get:
                with patch("telegram_media.time.sleep"):
                    result = _telegram_file("test-token", "file-id", destination)
            self.assertEqual(result.read_bytes(), b"voice-data")
            self.assertEqual(get.call_count, 3)

    def test_narration_mux_ffmpeg_uses_bounded_child_environment(self):
        source = (ROOT / "render-runner" / "app.py").read_text(encoding="utf-8")
        self.assertIn("from untraced_2d_engine.engine import encode_video, render_project, _ffmpeg_subprocess_env", source)
        self.assertIn("check=True, capture_output=True, text=True, env=_ffmpeg_subprocess_env()", source)

    def test_mastering_preserves_composition_without_extra_five_percent_crop(self):
        source = (ROOT / "render-runner" / "github_actions_render.py").read_text(encoding="utf-8")
        self.assertIn("force_original_aspect_ratio=increase,crop={width}:{height},fps=24,setsar=1", source)
        self.assertNotIn("iw*0.948", source)
        self.assertIn('"-b:a", "192k"', source)

    def test_final_delivery_ffmpeg_uses_bounded_child_environment(self):
        source = (ROOT / "render-runner" / "github_actions_render.py").read_text(encoding="utf-8")
        self.assertIn("from untraced_2d_engine.engine import _ffmpeg_subprocess_env", source)
        self.assertIn("check=True, capture_output=True, text=True, env=_ffmpeg_subprocess_env()", source)

    def test_telegram_preview_uses_native_resolution_size_budget_fallback_before_final_qc(self):
        source = (ROOT / "render-runner" / "github_actions_render.py").read_text(encoding="utf-8")
        self.assertIn("def _fit_telegram_preview_size", source)
        self.assertIn("for crf in (28, 29, 30)", source)
        self.assertIn('"slow"', source)
        self.assertIn('size_mb = _fit_telegram_preview_size(final)', source)
        self.assertIn('"-c:a", "copy"', source)
        self.assertLess(
            source.index("size_mb = _fit_telegram_preview_size(final)"),
            source.index('stage="final_qc", stage_status="running"'),
        )

    def test_render_dispatch_payload_is_file_backed_to_avoid_large_step_environment(self):
        workflow = (ROOT / ".github" / "workflows" / "untraced-free-render.yml").read_text(encoding="utf-8")
        runner = (ROOT / "render-runner" / "github_actions_render.py").read_text(encoding="utf-8")
        self.assertIn("UNTRACED_RENDER_PAYLOAD_FILE", workflow)
        self.assertIn('env_file.write("UNTRACED_RENDER_PAYLOAD_FILE=" + payload_path', workflow)
        self.assertNotIn('env_file.write("UNTRACED_RENDER_PAYLOAD<<', workflow)
        self.assertIn('Path(payload_file).read_text(encoding="utf-8")', runner)
        self.assertIn("UNTRACED_RENDER_PAYLOAD_FILE", runner)

    def test_d1_queue_failure_releases_the_event_driven_render_job_lease(self):
        source = (ROOT / "render-runner" / "poll_d1_render_queue.py").read_text(encoding="utf-8")
        self.assertIn("render_job_id = str((project.get(\"render\") or {}).get(\"job_id\") or \"\")", source)
        self.assertIn("UPDATE studio_jobs", source)
        self.assertIn("lease_expires_at = NULL", source)
        self.assertIn("UPDATE studio_projects", source)
        self.assertIn("current_job_id = NULL", source)

    def test_stale_failed_render_job_is_released_for_bounded_automatic_retry(self):
        source = (ROOT / "render-runner" / "poll_d1_render_queue.py").read_text(encoding="utf-8")
        self.assertIn("stale_failed_jobs = d1_query", source)
        self.assertIn("p.status = 'images_ready'", source)
        self.assertIn("json_extract(p.project_json, '$.render.status') = 'failed'", source)
        self.assertIn('"queue_retry_count": int(render_state.get("queue_retry_count") or 0) + 1', source)
        self.assertIn("COALESCE(json_extract(p.project_json, '$.render.queue_retry_count'), 0) < 3", source)
        self.assertIn("Released expired render lease", source)
        self.assertIn('"last_queue_retry_at": now', source)

    def test_owned_renderer_reports_animation_and_compositing_stage_boundaries(self):
        app_source = (ROOT / "render-runner" / "app.py").read_text(encoding="utf-8")
        workflow_source = (ROOT / "render-runner" / "github_actions_render.py").read_text(encoding="utf-8")
        self.assertIn('report_stage("animation_render", "running")', app_source)
        self.assertIn('report_stage("animation_render", "completed")', app_source)
        self.assertIn('report_stage("animation_render", "failed")', app_source)
        self.assertIn('report_stage("compositing", "running")', app_source)
        self.assertIn('report_stage("compositing", "completed")', app_source)
        self.assertIn('report_stage("compositing", "failed")', app_source)
        self.assertIn('progress_callback=lambda stage, status, details=None:', workflow_source)
        self.assertIn('progress_callback=report_progress', app_source)
        self.assertIn('progress_callback(progress)', (ROOT / 'untraced_2d_engine' / 'engine.py').read_text(encoding='utf-8'))
        self.assertIn('stage="mastering", stage_status="running"', workflow_source)
        self.assertIn('stage="final_qc", stage_status="completed"', workflow_source)


    def test_asset_paths_are_kept_inside_project_root(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            target = safe_asset_destination(root, "characters/lead/head.png")
            self.assertEqual(target, root / "characters" / "lead" / "head.png")
            self.assertTrue(root.resolve() in target.parents)

    def test_absolute_parent_and_windows_paths_are_rejected(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for unsafe in ("../outside.png", "characters/../../outside.png",
                           "/tmp/outside.png", r"characters\\head.png"):
                with self.subTest(path=unsafe):
                    with self.assertRaises(ValueError):
                        safe_asset_destination(root, unsafe)


    def test_private_drive_png_is_downloaded_only_after_sha256_and_mime_validation(self):
        content = bytes((137, 80, 78, 71, 13, 10, 26, 10)) + b"test-image-payload"
        digest = hashlib.sha256(content).hexdigest()
        session = FakeDownloadSession(content, "image/png")
        with TemporaryDirectory() as directory:
            target = Path(directory) / "characters" / "mira" / "head.png"
            result = download_private_drive_character_asset(
                worker_url="https://worker.example", token="runner-token",
                project_id="project_1234567890123456", user_id="123456789",
                character_id="mira", asset_type="rig_part", asset_name="head",
                expected_sha256=digest, destination=target, session=session,
            )
            self.assertEqual(result.read_bytes(), content)
            self.assertEqual(session.calls[0][2]["asset_name"], "head")

    def test_private_drive_asset_rejects_hash_mismatch_without_writing_file(self):
        content = bytes((137, 80, 78, 71, 13, 10, 26, 10)) + b"changed"
        session = FakeDownloadSession(content, "image/png")
        with TemporaryDirectory() as directory:
            target = Path(directory) / "head.png"
            with self.assertRaisesRegex(RuntimeError, "SHA-256"):
                download_private_drive_character_asset(
                    worker_url="https://worker.example", token="runner-token",
                    project_id="project_1234567890123456", user_id="123456789",
                    character_id="mira", asset_type="rig_part", asset_name="head",
                    expected_sha256="0" * 64, destination=target, session=session,
                )
            self.assertFalse(target.exists())

    def test_private_drive_manifest_requires_valid_identity_locked_json(self):
        content = json.dumps({"identity_lock": True, "character_id": "mira"}).encode()
        digest = hashlib.sha256(content).hexdigest()
        session = FakeDownloadSession(content, "application/json")
        with TemporaryDirectory() as directory:
            target = Path(directory) / "manifest.json"
            result = download_private_drive_character_asset(
                worker_url="https://worker.example", token="runner-token",
                project_id="project_1234567890123456", user_id="123456789",
                character_id="mira", asset_type="manifest", asset_name="character_asset_manifest",
                expected_sha256=digest, destination=target, session=session,
            )
            self.assertEqual(json.loads(result.read_text())["identity_lock"], True)

    def test_private_drive_asset_rejects_unsafe_path_and_missing_hash(self):
        content = bytes((137, 80, 78, 71, 13, 10, 26, 10)) + b"image"
        digest = hashlib.sha256(content).hexdigest()
        session = FakeDownloadSession(content, "image/png")
        with TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                download_private_drive_character_asset(
                    worker_url="https://worker.example", token="runner-token",
                    project_id="project_1234567890123456", user_id="123456789",
                    character_id="mira", asset_type="rig_part", asset_name="head",
                    expected_sha256="", destination=Path(directory) / "../outside.png",
                    session=session,
                )


    def test_private_character_asset_map_requires_all_qc_ready_checkpointed_parts(self):
        parts = {
            part: {"drive_file_id": "drive-" + part, "sha256": hashlib.sha256(part.encode()).hexdigest()}
            for part in REQUIRED_CHARACTER_ASSET_PARTS
        }
        pack = {
            "status": "ready",
            "reference": {"drive_file_id": "drive-reference", "sha256": "a" * 64},
            "manifest": {"drive_file_id": "drive-manifest", "sha256": "b" * 64},
            "rig_parts": parts,
        }
        mapping = build_private_character_asset_map({"mira": pack}, character_ids={"mira"})
        self.assertEqual(len(mapping), 18)
        self.assertEqual(mapping["characters/mira/head.png"]["asset_name"], "head")
        self.assertEqual(mapping["characters/mira/character_asset_manifest.json"]["asset_type"], "manifest")

    def test_private_character_asset_map_rejects_incomplete_pack(self):
        with self.assertRaisesRegex(ValueError, "not fully checkpointed"):
            build_private_character_asset_map(
                {"mira": {"status": "in_progress"}},
                character_ids={"mira"},
            )

    def test_qc_approved_private_manifest_attaches_rig_and_namespaced_assets(self):
        manifest = {
            "character_id": "mira",
            "identity_lock": True,
            "reference_sha256": "c" * 64,
            "visual_qc": {"status": "passed"},
            "assets": [
                {"id": "head", "filename": "head.png", "sha256": "a" * 64},
                {"id": "torso", "filename": "torso.png", "sha256": "b" * 64},
            ],
            "rig": [
                {"id": "torso", "asset": "torso.png"},
                {"id": "head", "asset": "head.png"},
                {"id": "right_hip_anchor", "asset": "torso.png", "constraints": {"helper_anchor": True}},
            ],
            "ik_chains": [],
        }
        descriptors = {
            "characters/mira/character_asset_manifest.json": {
                "character_id": "mira", "asset_type": "manifest",
            },
            "characters/mira/character_reference.png": {
                "character_id": "mira", "asset_type": "reference", "sha256": "c" * 64,
            },
            "characters/mira/head.png": {
                "character_id": "mira", "asset_type": "rig_part",
                "asset_name": "head", "sha256": "a" * 64,
            },
            "characters/mira/torso.png": {
                "character_id": "mira", "asset_type": "rig_part",
                "asset_name": "torso", "sha256": "b" * 64,
            },
        }
        with TemporaryDirectory() as directory:
            root = Path(directory)
            manifest_path = safe_asset_destination(root, "characters/mira/character_asset_manifest.json")
            manifest_path.parent.mkdir(parents=True, exist_ok=True)
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            result = attach_private_character_manifests(
                {"fps": 24, "scenes": [{"duration": 2, "sprites": [{"id": "mira", "character_id": "mira"}]}]},
                descriptors, root,
            )
        rig = result["characters"]["mira"]["rig"]
        self.assertEqual(rig[0]["asset"], "characters/mira/torso.png")
        self.assertEqual(rig[2]["asset"], "characters/mira/torso.png")
        self.assertEqual(rig[1]["asset"], "characters/mira/head.png")
        self.assertTrue(result["characters"]["mira"]["identity_lock"])

    def test_qc_approved_manifest_rejects_a_different_canonical_reference(self):
        manifest = {
            "character_id": "mira", "identity_lock": True,
            "reference_sha256": "a" * 64,
            "visual_qc": {"status": "passed"},
            "assets": [], "rig": [{"id": "head", "asset": "head.png"}], "ik_chains": [],
        }
        descriptors = {
            "characters/mira/character_asset_manifest.json": {
                "character_id": "mira", "asset_type": "manifest",
            },
            "characters/mira/character_reference.png": {
                "character_id": "mira", "asset_type": "reference", "sha256": "b" * 64,
            },
        }
        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = safe_asset_destination(root, "characters/mira/character_asset_manifest.json")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "canonical reference does not match"):
                attach_private_character_manifests(
                    {"scenes": [{"sprites": [{"character_id": "mira"}]}]}, descriptors, root,
                )

    def test_private_manifest_attach_preserves_generated_eye_and_mouth_states(self):
        assets = [
            {"id": part, "filename": part + ".png", "sha256": hashlib.sha256(part.encode()).hexdigest()}
            for part in ("head", "torso", "eyes", "mouth")
        ]
        manifest = {
            "character_id": "mira", "identity_lock": True,
            "reference_sha256": "c" * 64,
            "visual_qc": {"status": "passed"},
            "assets": assets,
            "rig": [
                {"id": "torso", "asset": "torso.png"},
                {"id": "head", "asset": "head.png"},
                {"id": "eyes", "asset": "eyes.png"},
                {"id": "mouth", "asset": "mouth.png"},
            ],
            "ik_chains": [],
        }
        descriptors = {
            "characters/mira/character_asset_manifest.json": {
                "character_id": "mira", "asset_type": "manifest",
            },
            "characters/mira/character_reference.png": {
                "character_id": "mira", "asset_type": "reference", "sha256": "c" * 64,
            },
        }
        for part in ("head", "torso", "eyes", "mouth"):
            descriptors["characters/mira/" + part + ".png"] = {
                "character_id": "mira", "asset_type": "rig_part",
                "asset_name": part, "sha256": hashlib.sha256(part.encode()).hexdigest(),
            }
        with TemporaryDirectory() as directory:
            root = Path(directory)
            manifest_path = safe_asset_destination(root, "characters/mira/character_asset_manifest.json")
            manifest_path.parent.mkdir(parents=True, exist_ok=True)
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            for name in ("head.png", "torso.png", "eyes.png", "mouth.png",
                         "eyes_closed.png", "mouth_half.png", "mouth_open.png"):
                (manifest_path.parent / name).write_bytes(b"test-image")
            project = {
                "scenes": [{"sprites": [{"character_id": "mira"}]}],
                "characters": {"mira": {"rig": [
                    {"id": "eyes", "asset": "characters/mira/eyes.png",
                     "states": {"open": "characters/mira/eyes.png", "closed": "characters/mira/eyes_closed.png"}},
                    {"id": "mouth", "asset": "characters/mira/mouth.png",
                     "states": {"closed": "characters/mira/mouth.png",
                                "half": "characters/mira/mouth_half.png",
                                "open": "characters/mira/mouth_open.png"},
                     "transition_seconds": 0.08},
                ]}},
            }
            result = attach_private_character_manifests(project, descriptors, root)
        by_id = {part["id"]: part for part in result["characters"]["mira"]["rig"]}
        self.assertEqual(by_id["eyes"]["states"]["closed"], "characters/mira/eyes_closed.png")
        self.assertEqual(by_id["mouth"]["states"]["half"], "characters/mira/mouth_half.png")
        self.assertEqual(by_id["mouth"]["states"]["open"], "characters/mira/mouth_open.png")
        self.assertEqual(by_id["mouth"]["transition_seconds"], 0.08)

    def test_manual_review_manifest_bypasses_visual_qc_but_keeps_structural_checks(self):
        manifest = {
            "character_id": "mira", "identity_lock": True,
            "visual_qc": {"status": "manual_review"},
            "assets": [], "rig": [{"id": "head", "asset": "head.png"}], "ik_chains": [],
        }
        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = safe_asset_destination(root, "characters/mira/character_asset_manifest.json")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "canonical reference does not match"):
                attach_private_character_manifests(
                    {"scenes": [{"sprites": [{"character_id": "mira"}]}]},
                    {"characters/mira/character_asset_manifest.json": {
                        "character_id": "mira", "asset_type": "manifest",
                    }},
                    root,
                )




if __name__ == "__main__":
    unittest.main()
